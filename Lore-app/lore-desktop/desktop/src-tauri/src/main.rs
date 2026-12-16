#![windows_subsystem = "windows"]

mod runtime;
mod webview;

use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, Ordering},
    },
    thread,
};
use tauri::{
    AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent,
    menu::{Menu, MenuItem, PredefinedMenuItem, Submenu},
};
use windows::Win32::{
    Foundation::HWND,
    UI::WindowsAndMessaging::{
        IDRETRY, IDYES, MB_DEFBUTTON2, MB_ICONERROR, MB_ICONQUESTION, MB_OK, MB_RETRYCANCEL,
        MB_YESNO, MESSAGEBOX_RESULT, MESSAGEBOX_STYLE, MessageBoxW,
    },
};
use windows_core::HSTRING;

use runtime::{Layout, ORIGIN, Services};

struct Desktop {
    layout: Layout,
    token: String,
    services: Mutex<Services>,
    closing: AtomicBool,
}

fn message(
    window: Option<&WebviewWindow>,
    text: &str,
    style: MESSAGEBOX_STYLE,
) -> MESSAGEBOX_RESULT {
    let owner = window
        .and_then(|window| window.hwnd().ok())
        .map(|handle| HWND(handle.0));
    unsafe { MessageBoxW(owner, &HSTRING::from(text), &HSTRING::from("Lore"), style) }
}

fn log_error(layout: &Layout, error: &str) {
    if let Ok(mut log) = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(layout.log())
    {
        let _ = writeln!(log, "[Lore] {error}");
    }
}

fn migrate_web_storage(data: &Path) -> std::io::Result<PathBuf> {
    let profile = data.join("webview2-profile");
    let source = data.join("desktop-profile/Local Storage/leveldb");
    if profile.exists() || !source.join("CURRENT").is_file() {
        return Ok(profile);
    }
    let staging = data.join(format!("webview2-migration-{}", std::process::id()));
    let target = staging.join("EBWebView/Default/Local Storage/leveldb");
    fs::create_dir(&staging)?;
    let copy = (|| {
        fs::create_dir_all(&target)?;
        for entry in fs::read_dir(&source)? {
            let entry = entry?;
            let name = entry.file_name();
            let name = name.to_string_lossy();
            if entry.file_type()?.is_file() && name != "LOCK" && name != "LOG" && name != "LOG.old"
            {
                fs::copy(entry.path(), target.join(entry.file_name()))?;
            }
        }
        fs::rename(&staging, &profile)
    })();
    if copy.is_err() {
        let _ = fs::remove_dir_all(&staging);
    }
    copy.map(|()| profile)
}

fn menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let action = |id, label, accelerator| MenuItem::with_id(app, id, label, true, accelerator);
    let back = action("back", "返回", Some("Alt+ArrowLeft"))?;
    let forward = action("forward", "前进", Some("Alt+ArrowRight"))?;
    let reload = action("reload", "刷新", Some("Ctrl+R"))?;
    let quit = action("quit", "退出", Some("Alt+F4"))?;
    let learning = Submenu::with_items(app, "学习", true, &[&back, &forward, &reload, &quit])?;
    let cut = PredefinedMenuItem::cut(app, Some("剪切"))?;
    let copy = PredefinedMenuItem::copy(app, Some("复制"))?;
    let paste = PredefinedMenuItem::paste(app, Some("粘贴"))?;
    let select = PredefinedMenuItem::select_all(app, Some("全选"))?;
    let edit = Submenu::with_items(app, "编辑", true, &[&cut, &copy, &paste, &select])?;
    let bigger = action("zoom-in", "放大", None)?;
    let smaller = action("zoom-out", "缩小", None)?;
    let reset = action("zoom-reset", "重置缩放", Some("Ctrl+0"))?;
    let fullscreen = action("fullscreen", "切换全屏", Some("F11"))?;
    let view = Submenu::with_items(app, "视图", true, &[&bigger, &smaller, &reset, &fullscreen])?;
    Menu::with_items(app, &[&learning, &edit, &view])
}

fn connect(window: WebviewWindow, desktop: Arc<Desktop>) {
    thread::spawn(move || {
        loop {
            let result = desktop
                .layout
                .start(&desktop.token, &desktop.services)
                .map_err(|error| error.to_string())
                .and_then(|()| {
                    window
                        .navigate(format!("{ORIGIN}/").parse().unwrap())
                        .map_err(|error| error.to_string())
                });
            let Err(error) = result else {
                return;
            };
            desktop.services.lock().unwrap().reset();
            if desktop.closing.load(Ordering::Acquire) {
                return;
            }
            log_error(&desktop.layout, &error);
            let prompt = format!("{error}\n\n启动日志：{}", desktop.layout.log().display());
            #[cfg(debug_assertions)]
            eprintln!("{prompt}");
            let (send, receive) = std::sync::mpsc::channel();
            let modal = window.clone();
            if window
                .run_on_main_thread(move || {
                    let _ = send.send(
                        message(
                            Some(&modal),
                            &prompt,
                            MB_RETRYCANCEL | MB_ICONERROR | MB_DEFBUTTON2,
                        ) == IDRETRY,
                    );
                })
                .is_err()
            {
                return;
            }
            if receive.recv() != Ok(true) {
                window.app_handle().exit(1);
                return;
            }
        }
    });
}

fn confirm_close(window: WebviewWindow, desktop: Arc<Desktop>) {
    if desktop.closing.swap(true, Ordering::AcqRel) {
        return;
    }
    thread::spawn(move || {
        let active = runtime::has_active_job(&desktop.token);
        let modal = window.clone();
        let _ = window.run_on_main_thread(move || {
            if active
                && message(
                    Some(&modal),
                    "课程正在生成。退出会中断生成。下次启动时可恢复已保存的进度。\n\n保存后退出？",
                    MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2,
                ) != IDYES
            {
                desktop.closing.store(false, Ordering::Release);
                return;
            }
            modal.app_handle().exit(0);
        });
    });
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let layout = Layout::detect()?;
    if layout.resources.is_some()
        && env::var("LORE_HARDWARE_ACCELERATION")
            .or_else(|_| env::var("STUDYMATE_HARDWARE_ACCELERATION"))
            .as_deref()
            != Ok("1")
    {
        let mut arguments = env::var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").unwrap_or_default();
        if !arguments
            .split_whitespace()
            .any(|argument| argument == "--disable-gpu")
        {
            arguments.push_str(" --disable-gpu");
        }
        // This runs before Tauri starts worker threads or creates a webview.
        unsafe {
            env::set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", arguments);
        }
    }
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|error| std::io::Error::other(error.to_string()))?;
    let desktop = Arc::new(Desktop {
        layout,
        token: bytes.iter().map(|byte| format!("{byte:02x}")).collect(),
        services: Mutex::default(),
        closing: AtomicBool::new(false),
    });
    let setup = Arc::clone(&desktop);
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .setup(move |app| {
            let profile = migrate_web_storage(&setup.layout.data).unwrap_or_else(|error| {
                log_error(&setup.layout, &format!("无法导入旧浏览器偏好：{error}"));
                setup.layout.data.join("webview2-profile")
            });
            let window = WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::External("about:blank".parse()?),
            )
            .title("Lore")
            .inner_size(1340.0, 878.0)
            .min_inner_size(880.0, 600.0)
            .visible(false)
            .zoom_hotkeys_enabled(true)
            .data_directory(profile)
            .menu(menu(app.handle())?)
            .on_navigation(|url| url.as_str() == "about:blank" || webview::is_local(url))
            .on_page_load(|window, event| {
                if event.event() == tauri::webview::PageLoadEvent::Finished
                    && webview::is_local(event.url())
                {
                    let _ = window.show();
                }
            })
            .on_menu_event(|window, event| {
                if let Some(window) = window.app_handle().get_webview_window("main") {
                    if event.id().as_ref() == "quit" {
                        let _ = window.close();
                    } else {
                        webview::menu_action(&window, event.id().as_ref());
                    }
                }
            })
            .build()?;
            let events = Arc::clone(&setup);
            let closing_window = window.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    confirm_close(closing_window.clone(), Arc::clone(&events));
                }
            });
            let connected = window.clone();
            window.with_webview(move |platform| {
                if let Err(error) = webview::configure(platform, &setup.token) {
                    let detail = format!(
                        "无法初始化 WebView2。请更新 Microsoft Edge WebView2 Runtime。\n\n{error}"
                    );
                    log_error(&setup.layout, &detail);
                    message(Some(&connected), &detail, MB_OK | MB_ICONERROR);
                    connected.app_handle().exit(1);
                } else {
                    connect(connected, setup);
                }
            })?;
            Ok(())
        })
        .build(tauri::generate_context!())?;

    app.run(move |_, event| {
        if matches!(event, RunEvent::Exit) {
            desktop.services.lock().unwrap().close();
        }
    });
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        message(
            None,
            &format!("Lore 无法启动。\n\n{error}"),
            MB_OK | MB_ICONERROR,
        );
        std::process::exit(1);
    }
}
