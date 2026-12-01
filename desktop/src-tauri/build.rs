fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "daemon_status", "daemon_restart", "daemon_stop",
                "autostart_status", "autostart_set", "notify",
                "desktop_session", "open_external_link",
            ]),
        ),
    )
    .expect("could not build CareerLens desktop permissions");
}
