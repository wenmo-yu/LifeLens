mod autostart;
mod daemon;
mod notifications;
mod tray;

use daemon::{DaemonState, SOURCE_URL};
use tauri::{Manager, RunEvent, WindowEvent};

#[tauri::command]
fn desktop_session(state: tauri::State<'_, DaemonState>) -> Option<serde_json::Value> {
    state.session()
}

fn external_web_url(value: &str) -> Result<tauri::Url, String> {
    if value.len() > 4096 || value.chars().any(char::is_control) {
        return Err("Invalid external link".into());
    }
    let url = tauri::Url::parse(value).map_err(|_| "Invalid external link")?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("Only HTTP(S) links without credentials are supported".into());
    }
    Ok(url)
}

#[tauri::command]
fn open_external_link(url: String) -> Result<(), String> {
    let url = external_web_url(&url)?;
    #[cfg(windows)]
    {
        use std::ffi::c_void;
        #[link(name = "shell32")]
        extern "system" {
            fn ShellExecuteW(
                window: *mut c_void, operation: *const u16, file: *const u16,
                parameters: *const u16, directory: *const u16, show: i32,
            ) -> isize;
        }
        let action: Vec<u16> = "open\0".encode_utf16().collect();
        let address: Vec<u16> = url.as_str().encode_utf16().chain([0]).collect();
        // The Windows shell opens the validated URL with the registered browser.
        let result = unsafe {
            ShellExecuteW(std::ptr::null_mut(), action.as_ptr(), address.as_ptr(),
                          std::ptr::null(), std::ptr::null(), 1)
        };
        if result <= 32 {
            return Err("The system could not open the browser".into());
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        let _ = url;
        Err("Opening external links is available on Windows".into())
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn external_links_only_accept_http_and_https_without_credentials() {
        assert!(super::external_web_url("https://example.com/path?foo=bar").is_ok());
        assert!(super::external_web_url("http://localhost:3000/path").is_ok());
        for input in ["file:///tmp/x", "javascript:alert(1)", "vscode://example.com/x",
                      "https://user@example.com/", "https://example.com/\n"] {
            assert!(super::external_web_url(input).is_err(), "{input}");
        }
    }
}

fn main() {
    let launched_by_autostart = autostart::launched_by_autostart(std::env::args());
    let app = tauri::Builder::default()
        .manage(DaemonState::from_env())
        .invoke_handler(tauri::generate_handler![
            daemon::daemon_status,
            daemon::daemon_restart,
            daemon::daemon_stop,
            autostart::autostart_status,
            autostart::autostart_set,
            notifications::notify,
            desktop_session,
            open_external_link
        ])
        .setup(move |app| {
            let resources = app.path().resource_dir().ok();
            let startup = app.state::<DaemonState>().spawn_if_configured(resources.as_deref());
            tray::setup(app)?;
            if let Some(window) = app.get_webview_window("main") {
                if let Some(startup) = startup {
                    let handle = app.handle().clone();
                    std::thread::spawn(move || {
                        if handle.state::<DaemonState>().wait_for_daemon(startup.pid) {
                            let url = if startup.use_http_frontend {
                                SOURCE_URL.parse().expect("valid desktop loopback URL")
                            } else {
                                window.url().expect("valid bundled frontend URL")
                            };
                            let _ = window.navigate(url);
                        } else {
                            eprintln!("[careerlens] source startup did not reach a healthy API");
                        }
                        if !launched_by_autostart {
                            let _ = window.show();
                        }
                    });
                } else if !launched_by_autostart {
                    let _ = window.show();
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("careerlens desktop host failed to build");

    app.run(|app, event| match event {
        // Closing the main window hides it; only the tray "退出" or the
        // OS session shutdown is allowed to end the Host and daemon.
        RunEvent::WindowEvent {
            label,
            event: WindowEvent::CloseRequested { api, .. },
            ..
        } => {
            api.prevent_close();
            if let Some(window) = app.get_webview_window(&label) {
                let _ = window.hide();
            }
            eprintln!("[careerlens] main window hidden to tray");
        }
        RunEvent::Exit => {
            app.state::<DaemonState>().shutdown();
        }
        _ => {}
    });
}
