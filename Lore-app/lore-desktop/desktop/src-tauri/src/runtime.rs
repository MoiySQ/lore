use std::{
    env, fs,
    io::{self, Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream},
    os::windows::{
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::Mutex,
    thread,
    time::Duration,
};

use windows::Win32::{
    Foundation::HANDLE,
    System::{
        JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
            SetInformationJobObject, TerminateJobObject,
        },
        Threading::CREATE_NO_WINDOW,
    },
};
use windows_core::PCWSTR;

pub const ORIGIN: &str = "http://127.0.0.1:18412";
pub const HEADER: &str = "x-lore-desktop";
const UI_ADDR: SocketAddr = SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, 18412));

pub struct Layout {
    pub root: PathBuf,
    pub resources: Option<PathBuf>,
    pub data: PathBuf,
}

impl Layout {
    pub fn detect() -> io::Result<Self> {
        let executable = env::current_exe()?;
        let resources = executable.parent().unwrap().join("resources");
        let marker = resources.join("lore-tauri.json");
        let (root, resources, default_data) = if marker.is_file() {
            let metadata: serde_json::Value = serde_json::from_slice(&fs::read(&marker)?)?;
            if metadata["layout"] != 3 {
                return Err(io::Error::other(
                    "发布目录的资源版本不匹配，请重新解压或安装。",
                ));
            }
            let local = env::var_os("LOCALAPPDATA")
                .ok_or_else(|| io::Error::other("Windows 本地应用目录不可用。"))?;
            (
                resources.join("lore"),
                Some(resources),
                PathBuf::from(local).join("Lore"),
            )
        } else {
            let source = env::var_os("LORE_SOURCE_ROOT").ok_or_else(|| {
                io::Error::other("缺少应用资源。请检查 resources 目录，或使用项目启动脚本。")
            })?;
            let root = PathBuf::from(source);
            (root.clone(), None, root.join("data"))
        };
        let data = env::var_os("LORE_DATA_DIR")
            .map(PathBuf::from)
            .unwrap_or(default_data);
        fs::create_dir_all(&data)?;
        Ok(Self {
            root,
            resources,
            data,
        })
    }

    pub fn log(&self) -> PathBuf {
        self.data.join("desktop-startup.log")
    }

    fn command(&self, exe: &Path, cwd: &Path, token: &str) -> Command {
        let mut command = Command::new(exe);
        command
            .current_dir(cwd)
            .env("LORE_ORIGIN", ORIGIN)
            .env("LORE_DESKTOP_TOKEN", token)
            .env("LORE_DATA_DIR", &self.data)
            .env("PYTHONUTF8", "1");
        if let Some(resources) = &self.resources {
            command
                .env("PYTHONHOME", resources.join("python"))
                .env("PYTHONNOUSERSITE", "1")
                .env("PYTHONDONTWRITEBYTECODE", "1")
                .env_remove("PYTHONPATH");
        }
        command
    }

    pub fn start(&self, token: &str, state: &Mutex<Services>) -> io::Result<()> {
        let backend = self.root.join("backend");
        let frontend = self.root.join(if self.resources.is_some() {
            "frontend"
        } else {
            "frontend/.next-desktop-static"
        });
        if !frontend.join("index.html").is_file() || !frontend.join("_next/static").is_dir() {
            return Err(io::Error::other("缺少静态界面，请重新构建或安装 Lore。"));
        }
        let python = match &self.resources {
            Some(resources) => resources.join("python/python.exe"),
            None => backend.join(".venv/Scripts/python.exe"),
        };
        let mut api = self.command(&python, &backend, token);
        api.env("LORE_STATIC_DIR", frontend);
        api.args([
            "-m",
            "uvicorn",
            "app.desktop_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            "18412",
        ]);
        {
            let mut services = state.lock().unwrap();
            if services.closing {
                return Err(io::Error::other("应用正在退出。"));
            }
            let mut group = ServiceGroup::new()?;
            group.spawn(&mut api, &self.log())?;
            services.group = Some(group);
        }
        for _ in 0..75 {
            {
                let mut services = state.lock().unwrap();
                let group = services
                    .group
                    .as_mut()
                    .ok_or_else(|| io::Error::other("本机服务已停止。"))?;
                for child in &mut group.children {
                    if let Some(status) = child.try_wait()? {
                        return Err(io::Error::other(format!("本机服务提前退出（{status}）。")));
                    }
                }
            }
            if request(UI_ADDR, "/api/health", token, 800)
                .is_ok_and(|body| body.contains("\"shared\":true"))
            {
                return Ok(());
            }
            thread::sleep(Duration::from_millis(400));
        }
        Err(io::Error::other("等待本机服务启动超时。"))
    }
}

#[derive(Default)]
pub struct Services {
    group: Option<ServiceGroup>,
    closing: bool,
}

impl Services {
    pub fn reset(&mut self) {
        self.group = None;
    }
    pub fn close(&mut self) {
        self.closing = true;
        self.reset();
    }
}

struct ServiceGroup {
    job: OwnedHandle,
    children: Vec<Child>,
}

impl ServiceGroup {
    fn new() -> io::Result<Self> {
        // A private Windows job makes descendant processes follow the app even after a crash.
        let job = unsafe {
            let raw = CreateJobObjectW(None, PCWSTR::null())?;
            OwnedHandle::from_raw_handle(raw.0)
        };
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        unsafe {
            SetInformationJobObject(
                HANDLE(job.as_raw_handle()),
                JobObjectExtendedLimitInformation,
                std::ptr::from_ref(&limits).cast(),
                std::mem::size_of_val(&limits) as u32,
            )?;
        }
        Ok(Self {
            job,
            children: Vec::new(),
        })
    }

    fn spawn(&mut self, command: &mut Command, log: &Path) -> io::Result<()> {
        let stdout = fs::OpenOptions::new().create(true).append(true).open(log)?;
        let stderr = stdout.try_clone()?;
        let mut child = command
            .creation_flags(CREATE_NO_WINDOW.0)
            .stdin(Stdio::null())
            .stdout(stdout)
            .stderr(stderr)
            .spawn()?;
        if let Err(error) = unsafe {
            AssignProcessToJobObject(
                HANDLE(self.job.as_raw_handle()),
                HANDLE(child.as_raw_handle()),
            )
        } {
            let _ = child.kill();
            let _ = child.wait();
            return Err(error.into());
        }
        self.children.push(child);
        Ok(())
    }
}

impl Drop for ServiceGroup {
    fn drop(&mut self) {
        let terminated = unsafe { TerminateJobObject(HANDLE(self.job.as_raw_handle()), 1) };
        for child in &mut self.children {
            if terminated.is_err() {
                let _ = child.kill();
            }
            let _ = child.wait();
        }
    }
}

fn request(address: SocketAddr, route: &str, token: &str, milliseconds: u64) -> io::Result<String> {
    let timeout = Duration::from_millis(milliseconds);
    let mut socket = TcpStream::connect_timeout(&address, timeout)?;
    socket.set_read_timeout(Some(timeout))?;
    socket.set_write_timeout(Some(timeout))?;
    write!(
        socket,
        "GET {route} HTTP/1.0\r\nHost: {address}\r\n{HEADER}: {token}\r\nConnection: close\r\n\r\n"
    )?;
    let mut response = String::new();
    socket.take(65536).read_to_string(&mut response)?;
    let (headers, body) = response
        .split_once("\r\n\r\n")
        .ok_or_else(|| io::Error::other("本机服务响应不完整。"))?;
    if headers
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        != Some("200")
    {
        return Err(io::Error::other("本机服务请求失败。"));
    }
    Ok(body.to_owned())
}

pub fn has_active_job(token: &str) -> bool {
    request(UI_ADDR, "/api/course-jobs", token, 1500)
        .ok()
        .and_then(|body| serde_json::from_str::<serde_json::Value>(&body).ok())
        .is_some_and(|body| {
            matches!(
                body["status"].as_str(),
                Some("queued" | "running" | "cancelling")
            )
        })
}
