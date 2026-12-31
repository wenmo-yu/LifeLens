//! System tray and "close means hide" behaviour.

use crate::daemon::DaemonState;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{App, Manager, Runtime};

const MENU_CAPTURE: &str = "quick_capture";
const MENU_THEME: &str = "toggle_theme";
const MENU_OPEN: &str = "open_main_window";
const MENU_QUIT: &str = "quit";
const MAIN_WINDOW: &str = "main";

pub fn setup<R: Runtime>(app: &App<R>) -> tauri::Result<()> {
    let capture = MenuItem::with_id(app, MENU_CAPTURE, "写一条记录", true, None::<&str>)?;
    let theme = MenuItem::with_id(app, MENU_THEME, "切换深浅色", true, None::<&str>)?;
    let open = MenuItem::with_id(app, MENU_OPEN, "打开主窗口", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, MENU_QUIT, "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&capture, &theme, &open, &quit])?;

    let tray = TrayIconBuilder::with_id("lifelens-main")
        .icon(icon_image())
        .tooltip("LifeLens")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            MENU_CAPTURE => open_capture(app),
            MENU_THEME => toggle_theme(app),
            MENU_OPEN => show_main_window(app),
            MENU_QUIT => {
                app.state::<DaemonState>().shutdown();
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(&tray.app_handle());
            }
        })
        .build(app)?;

    // Keep ownership inside the app so the icon lives as long as the process.
    app.manage(tray);
    Ok(())
}

pub fn show_main_window<R: Runtime>(app: &tauri::AppHandle<R>) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// User-triggered only: open the record page, never read the clipboard.
pub fn open_capture<R: Runtime>(app: &tauri::AppHandle<R>) {
    show_main_window(app);
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.eval("window.location.assign('/records?new=1')");
    }
}

/// Toggle the same persisted preference used by the web app and settings page.
pub fn toggle_theme<R: Runtime>(app: &tauri::AppHandle<R>) {
    show_main_window(app);
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.eval(
            "(() => { try { const k = 'lifelens:theme'; const cur = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'; const next = cur === 'dark' ? 'light' : 'dark'; localStorage.setItem(k, next); document.documentElement.dataset.theme = next; document.documentElement.style.colorScheme = next; document.querySelectorAll('meta[name=\"theme-color\"]').forEach(function(meta){meta.setAttribute('content', next === 'light' ? '#f6f2e9' : '#17130e');}); window.dispatchEvent(new Event('lifelens:theme-change')); } catch (e) {} })();"
        );
    }
}

fn icon_image() -> tauri::image::Image<'static> {
    let size = 32usize;
    let mut rgba = vec![0u8; size * size * 4];
    for y in 0..size {
        for x in 0..size {
            let dx = x as isize - 15;
            let dy = y as isize - 15;
            let distance = dx * dx + dy * dy;
            let color = if distance <= 200 && distance >= 50 {
                [240u8, 248u8, 255u8, 255u8]
            } else if distance < 50 {
                [196u8, 110u8, 42u8, 255u8]
            } else {
                [0u8, 0u8, 0u8, 0u8]
            };
            let offset = (y * size + x) * 4;
            rgba[offset..offset + 4].copy_from_slice(&color);
        }
    }
    let pixels: &'static [u8] = Box::leak(rgba.into_boxed_slice());
    tauri::image::Image::new(pixels, size as u32, size as u32)
}
