use tauri::{Url, WebviewWindow, webview::PlatformWebview};
use webview2_com::{
    CoTaskMemPWSTR,
    Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_PERMISSION_STATE_DENY, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL,
        COREWEBVIEW2_WEB_RESOURCE_REQUEST_SOURCE_KINDS_ALL, ICoreWebView2_22,
        ICoreWebView2NewWindowRequestedEventArgs3, ICoreWebView2Settings2,
    },
    NewWindowRequestedEventHandler, PermissionRequestedEventHandler,
    WebResourceRequestedEventHandler,
};
use windows::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};
use windows_core::{HSTRING, Interface, PCWSTR, PWSTR, w};

use crate::runtime::{HEADER, ORIGIN};

pub fn is_local(url: &Url) -> bool {
    url.origin().ascii_serialization() == ORIGIN
}

fn external_source(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
        && url.has_host()
        && url.username().is_empty()
        && url.password().is_none()
}

fn read_string(
    get: impl FnOnce(*mut PWSTR) -> windows_core::Result<()>,
) -> windows_core::Result<String> {
    let mut text = PWSTR::null();
    let result = get(&mut text);
    let text = CoTaskMemPWSTR::from(text);
    result?;
    Ok(text.to_string())
}

pub fn configure(platform: PlatformWebview, token: &str) -> windows_core::Result<()> {
    // All WebView2 interfaces are accessed on the UI thread.
    unsafe {
        let view = platform.controller().CoreWebView2()?;
        let settings: ICoreWebView2Settings2 = view.Settings()?.cast()?;
        let agent = read_string(|value| settings.UserAgent(value))?;
        settings.SetUserAgent(&HSTRING::from(format!(
            "{agent} StudyMateDesktop/{}",
            env!("CARGO_PKG_VERSION")
        )))?;

        let extended: ICoreWebView2_22 = view.cast()?;
        extended.AddWebResourceRequestedFilterWithRequestSourceKinds(
            &HSTRING::from(format!("{ORIGIN}/*")),
            COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL,
            COREWEBVIEW2_WEB_RESOURCE_REQUEST_SOURCE_KINDS_ALL,
        )?;
        let mut event = 0;
        let secret = HSTRING::from(token);
        let header = HSTRING::from(HEADER);
        view.add_WebResourceRequested(
            &WebResourceRequestedEventHandler::create(Box::new(move |_, args| {
                if let Some(args) = args {
                    let request = args.Request()?;
                    let uri = read_string(|value| request.Uri(value))?;
                    if Url::parse(&uri).is_ok_and(|url| is_local(&url)) {
                        request.Headers()?.SetHeader(&header, &secret)?;
                    }
                }
                Ok(())
            })),
            &mut event,
        )?;

        view.add_PermissionRequested(
            &PermissionRequestedEventHandler::create(Box::new(|_, args| {
                if let Some(args) = args {
                    args.SetState(COREWEBVIEW2_PERMISSION_STATE_DENY)?;
                }
                Ok(())
            })),
            &mut event,
        )?;
        view.add_NewWindowRequested(
            &NewWindowRequestedEventHandler::create(Box::new(|_, args| {
                let Some(args) = args else {
                    return Ok(());
                };
                args.SetHandled(true)?;
                let Ok(details) = args.cast::<ICoreWebView2NewWindowRequestedEventArgs3>() else {
                    return Ok(());
                };
                if read_string(|name| details.Name(name))? != "studymate-course-source" {
                    return Ok(());
                }
                let frame = details.OriginalSourceFrameInfo()?;
                let source = read_string(|value| frame.Source(value))?;
                let destination = read_string(|value| args.Uri(value))?;
                if Url::parse(&source).is_ok_and(|url| is_local(&url)) {
                    if let Ok(url) = Url::parse(&destination) {
                        if external_source(&url) {
                            ShellExecuteW(
                                None,
                                w!("open"),
                                &HSTRING::from(url.as_str()),
                                PCWSTR::null(),
                                PCWSTR::null(),
                                SW_SHOWNORMAL,
                            );
                        }
                    }
                }
                Ok(())
            })),
            &mut event,
        )?;
    }
    Ok(())
}

pub fn menu_action(window: &WebviewWindow, action: &str) {
    if action == "fullscreen" {
        if let Ok(current) = window.is_fullscreen() {
            let _ = window.set_fullscreen(!current);
        }
        return;
    }
    let action = action.to_owned();
    let _ = window.with_webview(move |platform| unsafe {
        let controller = platform.controller();
        if matches!(action.as_str(), "zoom-in" | "zoom-out" | "zoom-reset") {
            let mut current = 1.0;
            let _ = controller.ZoomFactor(&mut current);
            let factor: f64 = match action.as_str() {
                "zoom-in" => current * 1.2,
                "zoom-out" => current / 1.2,
                _ => 1.0,
            };
            let _ = controller.SetZoomFactor(factor.clamp(0.5, 3.0));
        } else if let Ok(view) = controller.CoreWebView2() {
            match action.as_str() {
                "back" => {
                    let _ = view.GoBack();
                }
                "forward" => {
                    let _ = view.GoForward();
                }
                "reload" => {
                    let _ = view.Reload();
                }
                _ => {}
            }
        }
    });
}
