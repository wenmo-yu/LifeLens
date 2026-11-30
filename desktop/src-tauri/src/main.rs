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
            desktop_session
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
