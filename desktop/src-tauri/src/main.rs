mod autostart;
mod daemon;
mod notifications;
mod tray;

use daemon::{DaemonState, SOURCE_URL};
use tauri::{Manager, RunEvent, WindowEvent};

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
            notifications::notify
        ])
        .setup(move |app| {
            let source_pid = app.state::<DaemonState>().spawn_if_configured();
            tray::setup(app)?;
            if let Some(window) = app.get_webview_window("main") {
                if let Some(pid) = source_pid {
                    let handle = app.handle().clone();
                    std::thread::spawn(move || {
                        if handle.state::<DaemonState>().wait_for_source(pid) {
                            let url = SOURCE_URL.parse().expect("valid desktop loopback URL");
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
