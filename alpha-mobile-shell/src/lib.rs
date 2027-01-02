use slint::ComponentHandle;
slint::include_modules!();

#[no_mangle]
fn android_main(app: android_activity::AndroidApp) {
    android_logger::init_once(android_logger::Config::default().with_max_level(log::LevelFilter::Info));
    log::info!("Alpha Shell iniciando...");
    
    slint::android::init(app).unwrap();
    let ui = AppWindow::new().expect("Error al crear UI");

    ui.set_status_text("Alpha Shell v0.1 - Núcleo listo. Esperando a Alpha Agent...".into());

    let ui_handle = ui.as_weak();
    ui.on_button_pressed(move || {
        if let Some(ui) = ui_handle.upgrade() {
            log::info!("Diagnóstico solicitado");
            ui.set_status_text("Enviando comando a Alpha Agent (Debian)...".into());
        }
    });

    let ui_handle_sync = ui.as_weak();
    ui.on_sync_pressed(move || {
        if let Some(ui) = ui_handle_sync.upgrade() {
            log::info!("Sincronización iniciada");
            ui.set_status_text("Sincronizando memoria SQLite con Debian...".into());
        }
    });

    ui.run().unwrap();
}
