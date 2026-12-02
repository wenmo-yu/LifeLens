//! Owns the optional daemon child process and the v1 control-plane client.
//!
//! This module never talks to the business database or HTTP API. All state
//! changes go through the named-pipe control protocol in
//! `contracts/daemon-control-v1.json`.

use serde::Deserialize;
use serde_json::{json, Value};
use std::env;
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

const DEFAULT_PIPE: &str = r"\\.\pipe\lifelens-daemon";
const SOURCE_CONFIG: &str = "lifelens-source.json";
pub const SOURCE_URL: &str = "http://127.0.0.1:8223/";

#[cfg(windows)]
fn open_session(mut sealed: Vec<u8>) -> Option<Value> {
    use std::ffi::c_void;

    #[repr(C)]
    struct Blob {
        size: u32,
        data: *mut u8,
    }
    #[link(name = "crypt32")]
    extern "system" {
        fn CryptUnprotectData(
            input: *const Blob,
            description: *mut *mut u16,
            entropy: *const Blob,
            reserved: *mut c_void,
            prompt: *const c_void,
            flags: u32,
            output: *mut Blob,
        ) -> i32;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn LocalFree(memory: *mut c_void) -> *mut c_void;
    }
    if sealed.is_empty() || sealed.len() > 16_384 {
        return None;
    }
    let input = Blob {
        size: sealed.len() as u32,
        data: sealed.as_mut_ptr(),
    };
    let mut output = Blob {
        size: 0,
        data: std::ptr::null_mut(),
    };
    // The user-scoped DPAPI blob matches the Python daemon format.
    unsafe {
        let ok = CryptUnprotectData(
            &input, std::ptr::null_mut(), std::ptr::null(), std::ptr::null_mut(),
            std::ptr::null(), 1, &mut output,
        );
        if ok == 0 || output.data.is_null() {
            return None;
        }
        let data = serde_json::from_slice(
            std::slice::from_raw_parts(output.data, output.size as usize),
        ).ok();
        LocalFree(output.data.cast());
        data
    }
}

#[cfg(not(windows))]
fn open_session(_sealed: Vec<u8>) -> Option<Value> {
    None
}

#[derive(Deserialize)]
struct SourceRuntime {
    python: PathBuf,
    backend: PathBuf,
    frontend: PathBuf,
    data_dir: PathBuf,
    #[serde(default)]
    demo: bool,
}

fn source_command() -> Result<Option<(Command, Option<PathBuf>)>, String> {
    let config_path = env::current_exe()
        .map_err(|error| error.to_string())?
        .with_file_name(SOURCE_CONFIG);
    let text = match fs::read_to_string(config_path) {
        Ok(text) => text,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error.to_string()),
    };
    let source: SourceRuntime = serde_json::from_str(&text).map_err(|error| error.to_string())?;
    if !source.python.is_absolute() || !source.python.is_file()
        || !source.backend.is_absolute() || !source.backend.join("app").is_dir()
        || !source.frontend.is_absolute() || !source.frontend.join("index.html").is_file()
        || !source.data_dir.is_absolute()
    {
        return Err("source runtime paths are invalid; rerun desktop/scripts/start.ps1".into());
    }
    let mut command = Command::new(&source.python);
    command
        .args(["-E", "-m", "app.runtime.daemon", "--source", "--data-dir"])
        .arg(&source.data_dir)
        .current_dir(&source.backend);
    if source.demo {
        command.arg("--frontend-dir").arg(&source.frontend);
        Ok(Some((command, None)))
    } else {
        command.arg("--private");
        Ok(Some((command, Some(source.data_dir.join("lifelens-desktop-session.dpapi")))))
    }
}

pub struct DaemonState {
    pipe_name: String,
    child: Mutex<Option<Child>>,
    stopping: AtomicBool,
    private_session: Mutex<Option<PathBuf>>,
    ready: AtomicBool,
}

pub struct Startup {
    pub pid: u32,
    pub use_http_frontend: bool,
}

impl DaemonState {
    pub fn from_env() -> Self {
        Self {
            pipe_name: env::var("LIFELENS_DAEMON_PIPE")
                .ok()
                .filter(|value| !value.is_empty())
                .unwrap_or_else(|| DEFAULT_PIPE.to_string()),
            child: Mutex::new(None),
            stopping: AtomicBool::new(false),
            private_session: Mutex::new(None),
            ready: AtomicBool::new(false),
        }
    }

    /// Start the configured packaged daemon or the repository source runtime.
    /// The child's stdio is discarded so no business content reaches our stdout.
    pub fn spawn_if_configured(&self, resources: Option<&Path>) -> Option<Startup> {
        if env::var("LIFELENS_DESKTOP_NO_DAEMON").as_deref() == Ok("1") {
            eprintln!("[lifelens] daemon autostart disabled by environment");
            return None;
        }
        let (mut command, source) = match self.configured_command(resources) {
            Ok(Some(command)) => command,
            Ok(None) => {
                eprintln!("[lifelens] daemon not configured; run desktop/scripts/start.ps1");
                return None;
            }
            Err(error) => {
                eprintln!("[lifelens] daemon configuration: {error}");
                return None;
            }
        };
        command
            .arg("--pipe")
            .arg(&self.pipe_name)
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        match command.spawn() {
            Ok(child) => {
                let pid = child.id();
                if let Ok(mut slot) = self.child.lock() {
                    *slot = Some(child);
                }
                eprintln!("[lifelens] daemon autostart requested");
                let packaged = self.private_session.lock().ok().is_some_and(|slot| slot.is_some());
                (source || packaged).then_some(Startup { pid, use_http_frontend: source })
            }
            Err(_) => {
                eprintln!("[lifelens] daemon autostart failed");
                None
            }
        }
    }

    fn configured_command(&self, resources: Option<&Path>) -> Result<Option<(Command, bool)>, String> {
        let daemon_exe = env::var("LIFELENS_DAEMON_EXE").unwrap_or_default();
        if daemon_exe.is_empty() {
            if let Some((command, session)) = source_command()? {
                let demo = session.is_none();
                if let Ok(mut slot) = self.private_session.lock() {
                    *slot = session;
                }
                return Ok(Some((command, demo)));
            }
            let Some(root) = resources.map(|directory| directory.join("runtime")) else {
                return Ok(None);
            };
            let python = root.join("python").join("python.exe");
            let backend = root.join("backend");
            if !python.is_file() || !backend.join("app").is_dir() {
                return Ok(None);
            }
            let data = env::var_os("LIFELENS_DESKTOP_DATA_DIR")
                .map(PathBuf::from)
                .or_else(|| env::var_os("LOCALAPPDATA").map(|value| {
                    PathBuf::from(value).join("LifeLens").join("Desktop")
                }))
                .filter(|value| value.is_absolute())
                .ok_or_else(|| "desktop data directory is unavailable".to_string())?;
            let mut command = Command::new(python);
            if let Ok(mut slot) = self.private_session.lock() {
                *slot = Some(data.join("lifelens-desktop-session.dpapi"));
            }
            command
                .args(["-E", "-m", "app.runtime.daemon", "--source", "--private", "--data-dir"])
                .arg(data)
                .arg("--sandbox-runtime")
                .arg(&root)
                .current_dir(backend);
            return Ok(Some((command, false)));
        }
        let api_exe = env::var("LIFELENS_API_EXE").unwrap_or_default();
        if !Path::new(&daemon_exe).is_file() || !Path::new(&api_exe).is_file() {
            return Err("packaged daemon and API executable paths must exist".into());
        }
        let mut command = Command::new(&daemon_exe);
        command.arg("--api-exe").arg(&api_exe);
        Ok(Some((command, false)))
    }

    pub fn session(&self) -> Option<Value> {
        if !self.ready.load(Ordering::SeqCst) || !self.child_running() {
            return None;
        }
        let path = self.private_session.lock().ok()?.clone()?;
        let sealed = fs::read(path).ok()?;
        let data = open_session(sealed)?;
        Some(json!({
            "token": data["token"].as_str()?,
            "user_id": data["user_id"].as_str()?,
        }))
    }

    fn child_running(&self) -> bool {
        self.child.lock().ok().and_then(|mut slot| {
            slot.as_mut().map(|child| matches!(child.try_wait(), Ok(None)))
        }).unwrap_or(false)
    }

    pub fn wait_for_daemon(&self, pid: u32) -> bool {
        let deadline = Instant::now() + Duration::from_secs(60);
        while Instant::now() < deadline {
            if !self.child_running() {
                return false;
            }
            if let Ok(status) = control::owned_status(&self.pipe_name, pid) {
                if status["backend"]["healthy"].as_bool() == Some(true) {
                    self.ready.store(true, Ordering::SeqCst);
                    return true;
                }
            }
            thread::sleep(Duration::from_millis(300));
        }
        false
    }

    /// Ask the daemon to stop. Idempotent from the Host's point of view.
    pub fn stop(&self) -> Result<Value, String> {
        self.ready.store(false, Ordering::SeqCst);
        if self.stopping.swap(true, Ordering::SeqCst) {
            return Ok(json!({ "stopping": true, "already_requested": true }));
        }
        control::send(&self.pipe_name, "stop", json!({}))
    }

    /// Exit path: send `stop`, then make sure an unreachable daemon does not
    /// leave a Host-owned daemon process behind. Never blocks on child exit.
    pub fn shutdown(&self) {
        let Some(mut child) = self.child.lock().ok().and_then(|mut slot| slot.take()) else {
            return;
        };
        if matches!(child.try_wait(), Ok(None)) && self.stop().is_err() {
            eprintln!("[lifelens] daemon control unavailable at exit");
            let _ = child.kill();
        }
    }
}

#[tauri::command]
pub fn daemon_status(state: tauri::State<'_, DaemonState>) -> Result<Value, String> {
    control::send(&state.pipe_name, "status", json!({}))
}

#[tauri::command]
pub fn daemon_restart(role: String, state: tauri::State<'_, DaemonState>) -> Result<Value, String> {
    if !matches!(role.as_str(), "api" | "worker" | "scheduler") {
        return Err("invalid daemon role (expected api, worker or scheduler)".to_string());
    }
    control::send(&state.pipe_name, "restart", json!({ "role": role }))
}

#[tauri::command]
pub fn daemon_stop(state: tauri::State<'_, DaemonState>) -> Result<Value, String> {
    state.stop()
}

#[cfg(windows)]
mod control {
    use super::*;

    const PROTOCOL: u32 = 1;
    const CLIENT: &str = "lifelens-desktop";
    const CLIENT_VERSION: &str = "0.4.0";
    const MAX_FRAME_BYTES: usize = 65_536;
    const PIPE_TIMEOUT_MS: u32 = 1500;
    const HANDSHAKE_ATTEMPTS: u32 = 3;
    const GENERIC_READ: u32 = 0x8000_0000;
    const GENERIC_WRITE: u32 = 0x4000_0000;
    const OPEN_EXISTING: u32 = 3;
    const INVALID_HANDLE_VALUE: isize = -1;
    const TH32CS_SNAPPROCESS: u32 = 2;

    type Handle = isize;

    #[repr(C)]
    struct ProcessEntry {
        size: u32,
        usage: u32,
        pid: u32,
        heap_id: usize,
        module_id: u32,
        threads: u32,
        parent_pid: u32,
        priority: i32,
        flags: u32,
        executable: [u16; 260],
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateFileW(
            lp_file_name: *const u16,
            dw_desired_access: u32,
            dw_share_mode: u32,
            lp_security_attributes: *mut std::ffi::c_void,
            dw_creation_disposition: u32,
            dw_flags_and_attributes: u32,
            h_template_file: Handle,
        ) -> Handle;
        fn WaitNamedPipeW(lp_named_pipe_name: *const u16, n_time_out: u32) -> i32;
        fn WriteFile(
            h_file: Handle,
            lp_buffer: *const u8,
            n_number_of_bytes_to_write: u32,
            lp_number_of_bytes_written: *mut u32,
            lp_overlapped: *mut std::ffi::c_void,
        ) -> i32;
        fn ReadFile(
            h_file: Handle,
            lp_buffer: *mut u8,
            n_number_of_bytes_to_read: u32,
            lp_number_of_bytes_read: *mut u32,
            lp_overlapped: *mut std::ffi::c_void,
        ) -> i32;
        fn CloseHandle(h_object: Handle) -> i32;
        fn GetNamedPipeServerProcessId(pipe: Handle, process_id: *mut u32) -> i32;
        fn CreateToolhelp32Snapshot(flags: u32, process_id: u32) -> Handle;
        fn Process32FirstW(snapshot: Handle, entry: *mut ProcessEntry) -> i32;
        fn Process32NextW(snapshot: Handle, entry: *mut ProcessEntry) -> i32;
    }

    fn wide(value: &str) -> Vec<u16> {
        value.encode_utf16().chain(std::iter::once(0)).collect()
    }

    fn open_pipe(pipe_name: &str) -> Result<Handle, String> {
        let name = wide(pipe_name);
        let handle = unsafe {
            CreateFileW(
                name.as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                0,
                std::ptr::null_mut(),
                OPEN_EXISTING,
                0,
                0,
            )
        };
        if handle == INVALID_HANDLE_VALUE {
            // A single-instance server may briefly be busy between accepts.
            unsafe {
                WaitNamedPipeW(name.as_ptr(), PIPE_TIMEOUT_MS);
                let retry = CreateFileW(
                    name.as_ptr(),
                    GENERIC_READ | GENERIC_WRITE,
                    0,
                    std::ptr::null_mut(),
                    OPEN_EXISTING,
                    0,
                    0,
                );
                if retry == INVALID_HANDLE_VALUE {
                    return Err("daemon pipe unavailable".to_string());
                }
                return Ok(retry);
            }
        }
        Ok(handle)
    }

    fn exchange(handle: Handle, frame: &Value) -> Result<Value, String> {
        let mut request = serde_json::to_vec(frame).map_err(|_| "control frame encoding failed")?;
        if request.len() >= MAX_FRAME_BYTES {
            return Err("control frame too large".to_string());
        }
        request.push(b'\n');

        let mut written: u32 = 0;
        let ok = unsafe {
            WriteFile(
                handle,
                request.as_ptr(),
                request.len() as u32,
                &mut written,
                std::ptr::null_mut(),
            )
        };
        if ok == 0 || written as usize != request.len() {
            return Err("daemon pipe write failed".to_string());
        }

        let mut response = vec![0u8; MAX_FRAME_BYTES];
        let mut read: u32 = 0;
        let ok = unsafe {
            ReadFile(
                handle,
                response.as_mut_ptr(),
                response.len() as u32,
                &mut read,
                std::ptr::null_mut(),
            )
        };
        if ok == 0 || read as usize > response.len() {
            return Err("daemon pipe read failed".to_string());
        }
        serde_json::from_slice(&response[..read as usize])
            .map_err(|_| "invalid control response".to_string())
    }

    fn close(handle: Handle) {
        unsafe {
            CloseHandle(handle);
        }
    }

    fn direct_child(pid: u32, parent: u32) -> bool {
        // A Windows venv shim may launch the interpreter as its direct child.
        // Use the OS process relationship, never a PID claimed by the pipe peer.
        unsafe {
            let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if snapshot == INVALID_HANDLE_VALUE {
                return false;
            }
            let mut entry: ProcessEntry = std::mem::zeroed();
            entry.size = std::mem::size_of::<ProcessEntry>() as u32;
            let mut found = false;
            let mut present = Process32FirstW(snapshot, &mut entry);
            while present != 0 {
                if entry.pid == pid {
                    found = entry.parent_pid == parent;
                    break;
                }
                present = Process32NextW(snapshot, &mut entry);
            }
            close(snapshot);
            found
        }
    }

    pub fn owned_status(pipe_name: &str, launcher_pid: u32) -> Result<Value, String> {
        send_command(pipe_name, "status", json!({}), Some(launcher_pid))
    }

    /// One connection carries `hello` and the actual command. The daemon's
    /// session state is per connection, so splitting frames across connections
    /// would always produce `not_ready`.
    pub fn send(pipe_name: &str, command: &str, params: Value) -> Result<Value, String> {
        send_command(pipe_name, command, params, None)
    }

    fn send_command(
        pipe_name: &str, command: &str, params: Value, launcher_pid: Option<u32>,
    ) -> Result<Value, String> {
        let hello = json!({
            "command": "hello",
            "params": {
                "protocol": PROTOCOL,
                "client": CLIENT,
                "client_version": CLIENT_VERSION
            }
        });
        let request = json!({ "command": command, "params": params });

        for _ in 0..HANDSHAKE_ATTEMPTS {
            let handle = open_pipe(pipe_name)?;
            let mut server_pid = 0;
            if let Some(pid) = launcher_pid {
                let identified = unsafe { GetNamedPipeServerProcessId(handle, &mut server_pid) };
                if identified == 0 || (server_pid != pid && !direct_child(server_pid, pid)) {
                    close(handle);
                    return Err("daemon pipe does not belong to the desktop child".to_string());
                }
            }
            let handshake = exchange(handle, &hello);
            match handshake {
                Ok(response) if response.get("ok") == Some(&Value::Bool(true)) => {
                    if response.get("protocol") != Some(&json!(PROTOCOL)) {
                        close(handle);
                        return Err("daemon protocol mismatch".to_string());
                    }
                    let result = exchange(handle, &request);
                    close(handle);
                    let response = result?;
                    if launcher_pid.is_some()
                        && response["daemon"]["pid"].as_u64() != Some(u64::from(server_pid))
                    {
                        return Err("daemon reported a different process from its pipe".to_string());
                    }
                    if response.get("ok") != Some(&Value::Bool(true)) {
                        let code = response
                            .get("code")
                            .and_then(Value::as_str)
                            .unwrap_or("unknown_error");
                        return Err(format!("daemon rejected command: {}", code));
                    }
                    return Ok(response);
                }
                Ok(response)
                    if response.get("code")
                        == Some(&Value::String("protocol_mismatch".to_string())) =>
                {
                    close(handle);
                    return Err("daemon protocol mismatch".to_string());
                }
                _ => {
                    close(handle);
                    continue;
                }
            }
        }
        Err("daemon handshake unavailable".to_string())
    }
}

#[cfg(not(windows))]
mod control {
    use super::*;

    pub fn send(_pipe_name: &str, _command: &str, _params: Value) -> Result<Value, String> {
        // No named pipes off Windows: the Host remains fully compilable and
        // the commands fail cleanly instead of touching any local process.
        Err("daemon control requires Windows named pipes".to_string())
    }

    pub fn owned_status(pipe_name: &str, _launcher_pid: u32) -> Result<Value, String> {
        send(pipe_name, "status", json!({}))
    }
}
