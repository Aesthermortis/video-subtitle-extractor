#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    collections::HashMap,
    env,
    fmt::Display,
    fs,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::{Arc, Mutex},
};
use tauri::{async_runtime::spawn_blocking, ipc::Channel, AppHandle, State};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

mod window_size;

#[derive(Default)]
struct Desktop {
    session: Arc<Mutex<Session>>,
    preview: Arc<Mutex<Option<PreviewWorker>>>,
}

struct PreviewWorker {
    child: Child,
    input: Option<ChildStdin>,
    output: BufReader<ChildStdout>,
}

impl PreviewWorker {
    fn start() -> DesktopResult<Self> {
        let (mut child, input) = engine(&json!({"action": "preview"}))?;
        let output = child.stdout.take().ok_or_else(|| problem("engineFailed"))?;
        Ok(Self {
            child,
            input: Some(input),
            output: BufReader::new(output),
        })
    }

    fn query(&mut self, request: &Value) -> DesktopResult<Value> {
        let input = self.input.as_mut().ok_or_else(|| problem("engineFailed"))?;
        writeln!(input, "{request}")
            .and_then(|_| input.flush())
            .map_err(failure)?;
        read_events(&mut self.output, None)
    }
}

impl Drop for PreviewWorker {
    fn drop(&mut self) {
        self.input.take();
        let _ = self.child.wait();
    }
}

fn request_preview(slot: &mut Option<PreviewWorker>, request: &Value) -> DesktopResult<Value> {
    if slot.is_none() {
        *slot = Some(PreviewWorker::start()?);
    }
    let response = slot.as_mut().unwrap().query(request);
    if response
        .as_ref()
        .is_err_and(|error| error["code"] == "engineFailed")
    {
        slot.take();
    }
    response
}

#[derive(Default)]
struct Session {
    videos: HashMap<u32, Video>,
    next_id: u32,
    active: Option<Extraction>,
    last_attempt: u64,
    cancelled_attempt: u64,
}

struct Video {
    path: PathBuf,
    identity: PathBuf,
    output: Option<PathBuf>,
}

struct Extraction {
    video_id: u32,
    attempt: u64,
    input: Option<ChildStdin>,
}

type DesktopResult<T> = Result<T, Value>;

fn problem(code: &str) -> Value {
    json!({ "code": code })
}

fn failure(error: impl Display) -> Value {
    json!({ "code": "engineFailed", "detail": error.to_string() })
}

fn runtime_root() -> DesktopResult<PathBuf> {
    let has_bridge = |root: &Path| root.join("backend/desktop_bridge.py").is_file();
    if let Some(path) = env::var_os("VSE_PROJECT_ROOT") {
        let root = PathBuf::from(path);
        return if root.is_absolute() && has_bridge(&root) {
            Ok(root)
        } else {
            Err(problem("runtimeNotFound"))
        };
    }

    let exe = env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(Path::to_owned));
    let cwd = env::current_dir().ok();
    exe.iter()
        .chain(cwd.iter())
        .flat_map(|start| start.ancestors())
        .find(|root| has_bridge(root))
        .map(Path::to_owned)
        .ok_or_else(|| problem("runtimeNotFound"))
}

fn engine(request: &Value) -> DesktopResult<(Child, ChildStdin)> {
    let root = runtime_root()?;
    let python = env::var_os("VSE_PYTHON")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            root.join(if cfg!(windows) {
                ".venv/Scripts/python.exe"
            } else {
                ".venv/bin/python"
            })
        });
    if !python.is_absolute() || !python.is_file() {
        return Err(problem("pythonNotFound"));
    }

    let mut command = Command::new(python);
    command
        .args(["-B", "-u", "-m", "backend.desktop_bridge"])
        .current_dir(root)
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }

    let mut child = command.spawn().map_err(failure)?;
    if let Some(mut diagnostics) = child.stderr.take() {
        std::thread::spawn(move || {
            let mut buffer = [0; 8192];
            while let Ok(count) = diagnostics.read(&mut buffer) {
                if count == 0 {
                    break;
                }
                let _ = std::io::stderr().write_all(&buffer[..count]);
            }
        });
    }
    let mut input = child.stdin.take().ok_or_else(|| problem("engineFailed"))?;
    let written = writeln!(input, "{request}").and_then(|_| input.flush());
    if let Err(error) = written {
        drop(input);
        let _ = child.wait();
        return Err(failure(error));
    }
    Ok((child, input))
}

fn read_reply(child: &mut Child, events: Option<&Channel<Value>>) -> DesktopResult<Value> {
    let output = child.stdout.take().ok_or_else(|| problem("engineFailed"))?;
    read_events(BufReader::new(output), events)
}

fn read_events(output: impl BufRead, events: Option<&Channel<Value>>) -> DesktopResult<Value> {
    for line in output.lines() {
        let event: Value = serde_json::from_str(&line.map_err(failure)?).map_err(failure)?;
        match event["type"].as_str() {
            Some("reply") => return Ok(event["value"].clone()),
            Some("error") => {
                return Err(json!({
                    "code": event["code"].as_str().unwrap_or("engineFailed"),
                    "detail": event["detail"],
                }));
            }
            Some("progress" | "log" | "subtitles") => {
                if let Some(channel) = events {
                    let _ = channel.send(event);
                }
            }
            Some("prepared") => {
                let channel = events.ok_or_else(|| problem("engineFailed"))?;
                channel.send(event).map_err(failure)?;
            }
            _ => return Err(failure("Unexpected message from the extraction engine.")),
        }
    }
    Err(failure("The extraction engine exited without a result."))
}

fn query(request: Value) -> DesktopResult<Value> {
    let (mut child, input) = engine(&request)?;
    drop(input);
    let reply = read_reply(&mut child, None);
    let exit = child.wait();
    let reply = reply?;
    if !exit.map_err(failure)?.success() {
        return Err(problem("engineFailed"));
    }
    Ok(reply)
}

#[tauri::command]
async fn extraction_settings() -> DesktopResult<Value> {
    spawn_blocking(|| query(json!({"action": "settings"})))
        .await
        .map_err(failure)?
}

#[tauri::command]
async fn set_locale(locale: String) -> DesktopResult<Value> {
    spawn_blocking(move || query(json!({"action": "set_locale", "locale": locale})))
        .await
        .map_err(failure)?
}

#[tauri::command]
async fn save_defaults(options: Value) -> DesktopResult<Value> {
    spawn_blocking(move || query(json!({"action": "save_defaults", "options": options})))
        .await
        .map_err(failure)?
}

#[tauri::command]
async fn set_output_directory(app: AppHandle, choose: bool) -> DesktopResult<Option<Value>> {
    spawn_blocking(move || {
        let directory = if choose {
            let Some(chosen) = app.dialog().file().blocking_pick_folder() else {
                return Ok(None);
            };
            Some(chosen.into_path().map_err(failure)?)
        } else {
            None
        };
        query(json!({"action": "set_output_directory", "directory": directory})).map(Some)
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
async fn load_locales() -> DesktopResult<Vec<Value>> {
    spawn_blocking(|| {
        let Some(entries) = runtime_root()
            .ok()
            .and_then(|root| fs::read_dir(root.join("desktop/locales")).ok())
        else {
            return Vec::new();
        };
        let mut catalogs = Vec::new();
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|ext| ext.to_str()) != Some("json")
                || !entry.file_type().is_ok_and(|kind| kind.is_file())
            {
                continue;
            }
            const MAX_CATALOG_BYTES: u64 = 128 * 1024;
            let Ok(file) = fs::File::open(&path) else {
                continue;
            };
            let mut contents = Vec::new();
            if file
                .take(MAX_CATALOG_BYTES + 1)
                .read_to_end(&mut contents)
                .is_err()
                || contents.len() as u64 > MAX_CATALOG_BYTES
            {
                continue;
            }
            if let Ok(catalog) = serde_json::from_slice::<Value>(&contents) {
                if catalog["locale"].as_str() == path.file_stem().and_then(|name| name.to_str()) {
                    catalogs.push(catalog);
                }
            }
        }
        catalogs
    })
    .await
    .map_err(failure)
}

#[tauri::command]
async fn open_videos(
    app: AppHandle,
    desktop: State<'_, Desktop>,
    file_type_label: String,
) -> DesktopResult<Vec<Value>> {
    let session = desktop.session.clone();
    spawn_blocking(move || {
        let chosen = app
            .dialog()
            .file()
            .add_filter(
                file_type_label,
                &[
                    "mp4", "mkv", "webm", "avi", "mov", "m4v", "ts", "flv", "mpg",
                ],
            )
            .blocking_pick_files();
        let Some(chosen) = chosen else {
            return Ok(Vec::new());
        };
        let paths = chosen
            .into_iter()
            .map(|file| {
                file.into_path()
                    .map_err(|error| json!({"code": "openFailed", "detail": error.to_string()}))
            })
            .collect::<DesktopResult<Vec<_>>>()?;
        let mut current = session.lock().map_err(failure)?;
        let mut added = Vec::new();
        for path in paths {
            let identity = path.canonicalize().unwrap_or_else(|_| path.clone());
            if current
                .videos
                .values()
                .any(|video| video.identity == identity)
            {
                continue;
            }
            let id = current.next_id;
            current.next_id += 1;
            let name = path
                .file_name()
                .unwrap_or(path.as_os_str())
                .to_string_lossy();
            added.push(json!({"id": id, "name": name}));
            current.videos.insert(
                id,
                Video {
                    path,
                    identity,
                    output: None,
                },
            );
        }
        Ok(added)
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
async fn preview_frame(id: u32, frame: u32, desktop: State<'_, Desktop>) -> DesktopResult<Value> {
    preview_query(desktop, id, json!({"action": "frame", "frame": frame})).await
}

#[tauri::command]
async fn preview_dimensions(id: u32, desktop: State<'_, Desktop>) -> DesktopResult<Value> {
    preview_query(desktop, id, json!({"action": "dimensions"})).await
}

async fn preview_query(
    desktop: State<'_, Desktop>,
    id: u32,
    mut request: Value,
) -> DesktopResult<Value> {
    let session = desktop.session.clone();
    let preview = desktop.preview.clone();
    spawn_blocking(move || {
        let mut slot = preview.lock().map_err(failure)?;
        let path = session
            .lock()
            .map_err(failure)?
            .videos
            .get(&id)
            .map(|video| video.path.clone())
            .ok_or_else(|| problem("noVideo"))?;
        request["path"] = json!(path);
        request_preview(&mut slot, &request)
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
async fn extract(
    id: u32,
    attempt: u64,
    options: Value,
    region: Option<[u32; 4]>,
    output_directory: Option<PathBuf>,
    on_event: Channel<Value>,
    desktop: State<'_, Desktop>,
) -> DesktopResult<Value> {
    let session = desktop.session.clone();
    let mut child = {
        let mut state = session.lock().map_err(failure)?;
        if state.active.is_some() {
            return Err(problem("busy"));
        }
        state.last_attempt = attempt;
        if state.cancelled_attempt == attempt {
            return Ok(json!({"status": "cancelled"}));
        }
        let video = state.videos.get(&id).ok_or_else(|| problem("noVideo"))?;
        let (child, input) = engine(&json!({
            "action": "extract",
            "path": &video.path,
            "region": region,
            "output_directory": output_directory,
            "options": options,
        }))?;
        state.active = Some(Extraction {
            video_id: id,
            attempt,
            input: Some(input),
        });
        child
    };

    spawn_blocking(move || {
        let result = read_reply(&mut child, Some(&on_event));
        if let Some(active) = &mut session.lock().map_err(failure)?.active {
            active.input.take();
        }
        let exit = child.wait();
        let mut state = session.lock().map_err(failure)?;
        state.active = None;
        let value = result?;
        if !exit.map_err(failure)?.success() {
            return Err(problem("extractionFailed"));
        }
        if value["status"] == "completed" {
            let path = value["path"]
                .as_str()
                .ok_or_else(|| failure("The engine did not provide the published SRT path."))?;
            if let Some(video) = state.videos.get_mut(&id) {
                video.output = Some(PathBuf::from(path));
            }
        }
        Ok(value)
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
async fn publish_extraction(
    id: u32,
    attempt: u64,
    cues: Value,
    desktop: State<'_, Desktop>,
) -> DesktopResult<()> {
    let session = desktop.session.clone();
    spawn_blocking(move || {
        let mut input = session
            .lock()
            .map_err(failure)?
            .active
            .as_mut()
            .filter(|active| active.video_id == id && active.attempt == attempt)
            .and_then(|active| active.input.take())
            .ok_or_else(|| problem("extractionFailed"))?;
        let document = json!({ "cues": cues });
        writeln!(input, "{document}")
            .and_then(|_| input.flush())
            .map_err(failure)
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
fn cancel_extraction(id: u32, attempt: u64, desktop: State<'_, Desktop>) -> DesktopResult<()> {
    let mut state = desktop.session.lock().map_err(failure)?;
    if let Some(active) = &mut state.active {
        if active.video_id == id && active.attempt == attempt {
            // EOF requests cooperative cleanup in the Python bridge.
            active.input.take();
        }
    } else if attempt > state.last_attempt {
        state.cancelled_attempt = attempt;
    }
    Ok(())
}

#[tauri::command]
async fn remove_video(id: u32, desktop: State<'_, Desktop>) -> DesktopResult<()> {
    let session = desktop.session.clone();
    let preview = desktop.preview.clone();
    spawn_blocking(move || {
        let mut slot = preview.lock().map_err(failure)?;
        let mut state = session.lock().map_err(failure)?;
        if state
            .active
            .as_ref()
            .is_some_and(|active| active.video_id == id)
        {
            return Err(problem("busy"));
        }
        let removed = state.videos.remove(&id);
        let empty = state.videos.is_empty();
        drop(state);
        if empty {
            slot.take();
        } else if let Some(video) = removed {
            if slot.is_some() {
                let result =
                    request_preview(&mut slot, &json!({"action": "release", "path": video.path}));
                if result.is_err() {
                    slot.take();
                }
            }
        }
        Ok(())
    })
    .await
    .map_err(failure)?
}

#[tauri::command]
fn reveal_file(
    app: AppHandle,
    id: u32,
    subtitle: bool,
    desktop: State<'_, Desktop>,
) -> DesktopResult<()> {
    let state = desktop.session.lock().map_err(failure)?;
    let video = state.videos.get(&id).ok_or_else(|| problem("noVideo"))?;
    let code = if subtitle {
        "revealFailed"
    } else {
        "videoMissing"
    };
    let path = if subtitle {
        video.output.as_ref()
    } else {
        Some(&video.path)
    }
    .filter(|file| file.is_file())
    .cloned()
    .ok_or_else(|| problem(code))?;
    drop(state);
    app.opener()
        .reveal_item_in_dir(path)
        .map_err(|error| json!({"code": code, "detail": error.to_string()}))
}

#[tauri::command]
async fn save_review(
    desktop: State<'_, Desktop>,
    id: u32,
    source_digest: String,
    cues: Value,
) -> DesktopResult<Value> {
    let session = desktop.session.clone();
    spawn_blocking(move || {
        let state = session.lock().map_err(failure)?;
        let video = state.videos.get(&id).ok_or_else(|| problem("noVideo"))?;
        let source = video.output.as_ref().ok_or_else(|| problem("reviewFailed"))?;
        query(json!({
            "action": "save_review",
            "source": source,
            "source_digest": source_digest,
            "cues": cues
        }))
    })
    .await
    .map_err(failure)?
}

fn main() {
    tauri::Builder::default()
        .manage(Desktop::default())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            window_size::remember(app);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            extraction_settings,
            set_locale,
            save_defaults,
            set_output_directory,
            load_locales,
            open_videos,
            preview_frame,
            preview_dimensions,
            extract,
            publish_extraction,
            cancel_extraction,
            remove_video,
            reveal_file,
            save_review
        ])
        .run(tauri::generate_context!())
        .expect("could not run Video Subtitle Extractor");
}
