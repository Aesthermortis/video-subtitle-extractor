use std::{fs, sync::Mutex};
use tauri::{App, LogicalSize, Manager, WindowEvent};

pub fn remember(app: &App) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let Some(config) = app
        .config()
        .app
        .windows
        .iter()
        .find(|config| config.label == "main")
    else {
        let _ = window.center();
        let _ = window.show();
        return;
    };
    let minimum = [
        config.min_width.unwrap_or(0.0),
        config.min_height.unwrap_or(0.0),
    ];
    let directory = app.path().app_config_dir().ok();
    let path = directory
        .as_ref()
        .map(|directory| directory.join("window-size.json"));
    let preferred = path
        .as_ref()
        .and_then(|path| fs::read(path).ok())
        .and_then(|bytes| serde_json::from_slice::<[u32; 2]>(&bytes).ok())
        .map(|size| size.map(f64::from))
        .filter(|[width, height]| *width >= minimum[0] && *height >= minimum[1])
        .unwrap_or([config.width, config.height]);

    if let (Ok(Some(monitor)), Ok(outer), Ok(inner)) = (
        window.current_monitor(),
        window.outer_size(),
        window.inner_size(),
    ) {
        let work = monitor.work_area().size;
        let scale = monitor.scale_factor();
        let available_width = work
            .width
            .saturating_sub(outer.width.saturating_sub(inner.width));
        let available_height = work
            .height
            .saturating_sub(outer.height.saturating_sub(inner.height));
        let width = preferred[0].clamp(
            minimum[0],
            (f64::from(available_width) / scale).max(minimum[0]),
        );
        let height = preferred[1].clamp(
            minimum[1],
            (f64::from(available_height) / scale).max(minimum[1]),
        );
        let _ = window.set_size(LogicalSize::new(width, height));
    }
    let _ = window.center();
    let _ = window.show();

    let (Some(directory), Some(path)) = (directory, path) else {
        return;
    };
    let last_normal_size = Mutex::new(None);
    let measured = window.clone();
    window.on_window_event(move |event| {
        let Ok(mut size) = last_normal_size.lock() else {
            return;
        };
        if matches!(
            event,
            WindowEvent::Resized(_) | WindowEvent::CloseRequested { .. }
        ) && measured.is_maximized().ok() == Some(false)
            && measured.is_minimized().ok() == Some(false)
        {
            if let (Ok(inner), Ok(scale)) = (measured.inner_size(), measured.scale_factor()) {
                let logical = inner.to_logical::<u32>(scale);
                if f64::from(logical.width) >= minimum[0] && f64::from(logical.height) >= minimum[1]
                {
                    *size = Some([logical.width, logical.height]);
                }
            }
        }
        if matches!(event, WindowEvent::CloseRequested { .. }) {
            if let Some(size) = *size {
                if fs::create_dir_all(&directory).is_ok() {
                    let _ = fs::write(&path, format!("[{},{}]", size[0], size[1]));
                }
            }
        }
    });
}
