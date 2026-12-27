// Prevents an additional console window on Windows in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tauri::menu::{CheckMenuItem, MenuBuilder, MenuId, MenuItem, MenuItemKind, SubmenuBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::{DownloadEvent, NewWindowResponse};
use tauri::{
    AppHandle, Manager, Runtime, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent,
};

const WINDOW_LABEL: &str = "main";
const WINDOW_TITLE: &str = "Solune · 拾光";
const WINDOW_STATE_FILE: &str = "window-state.txt";
const RECONFIGURE_URL: &str = "https://solune.invalid/reconfigure";
const DEFAULT_WIDTH: f64 = 1280.0;
const DEFAULT_HEIGHT: f64 = 820.0;
const MIN_WIDTH: f64 = 960.0;
const MIN_HEIGHT: f64 = 640.0;
const MAX_WINDOW_DIMENSION: f64 = 8192.0;
const MIN_ZOOM: f64 = 0.5;
const MAX_ZOOM: f64 = 2.0;
const DEFAULT_ZOOM: f64 = 1.0;
const ZOOM_STEP: f64 = 0.1;
const ALWAYS_ON_TOP_ID: &str = "always_on_top";

/// Shared navigation state for the single main webview.
///
/// The first remote origin visited after the local setup page is treated as the configured Solune
/// server. Same-origin navigation stays inside the app; links to any other origin are handed to the
/// system browser instead of being loaded in the privileged desktop webview. Only the explicit
/// "reconfigure" menu action, the injected desktop bridge, or first launch from the local setup page
/// may return to the local shell and clear the active origin.
#[derive(Clone, Default)]
struct ShellState {
    local_base: Arc<Mutex<Option<Url>>>,
    active_origin: Arc<Mutex<Option<String>>>,
    quitting: Arc<AtomicBool>,
    window_state_path: Arc<Mutex<Option<PathBuf>>>,
    zoom: Arc<Mutex<f64>>,
    /// Last known non-maximized inner size so restoring a maximized window keeps a usable normal size.
    normal_size: Arc<Mutex<Option<(f64, f64)>>>,
}

impl ShellState {
    fn new() -> Self {
        Self {
            zoom: Arc::new(Mutex::new(DEFAULT_ZOOM)),
            ..Self::default()
        }
    }

    fn reset_active_origin(&self) {
        if let Ok(mut active) = self.active_origin.lock() {
            *active = None;
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct WindowGeometry {
    width: f64,
    height: f64,
    maximized: bool,
    zoom: f64,
}

impl WindowGeometry {
    fn defaults() -> Self {
        Self {
            width: DEFAULT_WIDTH,
            height: DEFAULT_HEIGHT,
            maximized: false,
            zoom: DEFAULT_ZOOM,
        }
    }

    fn sanitized(self) -> Self {
        let width = if self.width.is_finite() {
            self.width.clamp(MIN_WIDTH, MAX_WINDOW_DIMENSION)
        } else {
            DEFAULT_WIDTH
        };
        let height = if self.height.is_finite() {
            self.height.clamp(MIN_HEIGHT, MAX_WINDOW_DIMENSION)
        } else {
            DEFAULT_HEIGHT
        };
        Self {
            width,
            height,
            maximized: self.maximized,
            zoom: normal_zoom(self.zoom),
        }
    }

    /// Parse both the legacy 3-field format (`width height maximized`) and the current
    /// 4-field format that also remembers the page zoom.
    fn parse(raw: &str) -> Option<Self> {
        let mut parts = raw.split_whitespace();
        let width = parts.next()?.parse::<f64>().ok()?;
        let height = parts.next()?.parse::<f64>().ok()?;
        let maximized = match parts.next()? {
            "1" | "true" => true,
            "0" | "false" => false,
            _ => return None,
        };
        let zoom = match parts.next() {
            Some(value) => value.parse::<f64>().ok()?,
            None => DEFAULT_ZOOM,
        };
        if parts.next().is_some() {
            return None;
        }
        Some(
            Self {
                width,
                height,
                maximized,
                zoom,
            }
            .sanitized(),
        )
    }

    fn serialize(self) -> String {
        let geometry = self.sanitized();
        format!(
            "{:.0} {:.0} {} {:.1}\n",
            geometry.width,
            geometry.height,
            if geometry.maximized { 1 } else { 0 },
            geometry.zoom
        )
    }
}

fn load_window_geometry(path: &Path) -> Option<WindowGeometry> {
    let raw = std::fs::read_to_string(path).ok()?;
    WindowGeometry::parse(&raw)
}

fn save_window_geometry(path: &Path, geometry: WindowGeometry) {
    if let Some(parent) = path.parent() {
        if std::fs::create_dir_all(parent).is_err() {
            return;
        }
    }
    let _ = std::fs::write(path, geometry.serialize());
}

fn current_logical_size<R: Runtime>(window: &WebviewWindow<R>) -> (f64, f64) {
    let scale = window.scale_factor().unwrap_or(1.0);
    window
        .inner_size()
        .map(|size| {
            let logical = size.to_logical::<f64>(scale);
            (logical.width, logical.height)
        })
        .unwrap_or((DEFAULT_WIDTH, DEFAULT_HEIGHT))
}

fn current_window_geometry<R: Runtime>(
    window: &WebviewWindow<R>,
    state: &ShellState,
) -> WindowGeometry {
    let maximized = window.is_maximized().unwrap_or(false);
    let fullscreen = window.is_fullscreen().unwrap_or(false);
    let minimized = window.is_minimized().unwrap_or(false);
    let normal = state.normal_size.lock().ok().and_then(|guard| *guard);
    let (width, height) = effective_geometry_size(
        maximized,
        fullscreen,
        minimized,
        current_logical_size(window),
        normal,
    );
    let zoom = state
        .zoom
        .lock()
        .map(|guard| *guard)
        .unwrap_or(DEFAULT_ZOOM);
    WindowGeometry {
        width,
        height,
        maximized,
        zoom,
    }
    .sanitized()
}

fn is_usable_normal_size(width: f64, height: f64) -> bool {
    width.is_finite()
        && height.is_finite()
        && (MIN_WIDTH..=MAX_WINDOW_DIMENSION).contains(&width)
        && (MIN_HEIGHT..=MAX_WINDOW_DIMENSION).contains(&height)
}

fn effective_geometry_size(
    maximized: bool,
    fullscreen: bool,
    minimized: bool,
    current: (f64, f64),
    normal: Option<(f64, f64)>,
) -> (f64, f64) {
    let usable = is_usable_normal_size(current.0, current.1);
    if maximized || fullscreen || minimized || !usable {
        if let Some((normal_width, normal_height)) = normal {
            return (normal_width, normal_height);
        }
        if minimized || !usable {
            return (DEFAULT_WIDTH, DEFAULT_HEIGHT);
        }
    }
    current
}

fn record_normal_size<R: Runtime>(window: &WebviewWindow<R>, state: &ShellState) {
    if window.is_maximized().unwrap_or(false) || window.is_fullscreen().unwrap_or(false) {
        return;
    }
    let (width, height) = current_logical_size(window);
    // Minimizing or a transient platform resize can report zero/tiny dimensions; never overwrite
    // the last usable normal size with those placeholder values.
    if !is_usable_normal_size(width, height) {
        return;
    }
    if let Ok(mut guard) = state.normal_size.lock() {
        *guard = Some((width, height));
    }
}

fn persist_window_state<R: Runtime>(window: &WebviewWindow<R>, state: &ShellState) {
    let path = match state.window_state_path.lock() {
        Ok(guard) => guard.clone(),
        Err(_) => None,
    };
    if let Some(path) = path {
        save_window_geometry(&path, current_window_geometry(window, state));
    }
}

fn normal_zoom(value: f64) -> f64 {
    if !value.is_finite() {
        return DEFAULT_ZOOM;
    }
    ((value.clamp(MIN_ZOOM, MAX_ZOOM)) * 10.0).round() / 10.0
}

fn next_zoom(current: f64, delta: f64) -> f64 {
    let base = if current.is_finite() {
        current
    } else {
        DEFAULT_ZOOM
    };
    normal_zoom(base + delta)
}

fn apply_zoom(app: &AppHandle, delta: Option<f64>) {
    let state = app.state::<ShellState>();
    let value = {
        let mut zoom = match state.zoom.lock() {
            Ok(guard) => guard,
            Err(_) => return,
        };
        *zoom = match delta {
            Some(step) => next_zoom(*zoom, step),
            None => DEFAULT_ZOOM,
        };
        *zoom
    };
    if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
        let _ = window.set_zoom(value);
        persist_window_state(&window, state.inner());
    }
}

fn toggle_always_on_top(app: &AppHandle) {
    let Some(window) = app.get_webview_window(WINDOW_LABEL) else {
        return;
    };
    let next = !window.is_always_on_top().unwrap_or(false);
    if window.set_always_on_top(next).is_err() {
        return;
    }
    let menu = window.menu().or_else(|| app.menu());
    if let Some(menu) = menu {
        let id = MenuId::new(ALWAYS_ON_TOP_ID);
        if let Some(MenuItemKind::Check(item)) = menu.get(&id) {
            let _ = item.set_checked(next);
        }
    }
}

fn toggle_fullscreen(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
        let next = !window.is_fullscreen().unwrap_or(false);
        let _ = window.set_fullscreen(next);
    }
}

fn sanitize_download_name(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .filter(|ch| {
            !ch.is_control() && !matches!(ch, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|')
        })
        .collect();
    let trimmed = cleaned.trim_matches(|ch: char| ch == '.' || ch == ' ' || ch == '\t');
    let limited: String = trimmed.chars().take(120).collect();
    let safe = limited
        .trim_end_matches(|ch: char| ch == '.' || ch == ' ' || ch == '\t')
        .to_string();
    if safe.is_empty() {
        return "solune-download".to_string();
    }
    let stem = safe.split('.').next().unwrap_or("").to_ascii_lowercase();
    let reserved = matches!(
        stem.as_str(),
        "con"
            | "prn"
            | "aux"
            | "nul"
            | "com1"
            | "com2"
            | "com3"
            | "com4"
            | "com5"
            | "com6"
            | "com7"
            | "com8"
            | "com9"
            | "lpt1"
            | "lpt2"
            | "lpt3"
            | "lpt4"
            | "lpt5"
            | "lpt6"
            | "lpt7"
            | "lpt8"
            | "lpt9"
    );
    if reserved {
        format!("_{safe}")
    } else {
        safe
    }
}

fn unique_download_path(directory: &Path, raw_name: &str) -> PathBuf {
    let name = sanitize_download_name(raw_name);
    let first = directory.join(&name);
    if !first.exists() {
        return first;
    }
    let (stem, extension) = match name.rsplit_once('.') {
        Some((stem, extension)) if !stem.is_empty() && !extension.is_empty() => {
            (stem.to_string(), format!(".{extension}"))
        }
        _ => (name.clone(), String::new()),
    };
    for index in 1..=9999 {
        let candidate = directory.join(format!("{stem} ({index}){extension}"));
        if !candidate.exists() {
            return candidate;
        }
    }
    directory.join(format!("{stem}-{}{extension}", std::process::id()))
}

/// Keep webview downloads (posters, collections exports) working across all three desktop
/// runtimes: Wry only installs its download delegate when `on_download` is registered.
fn handle_download<R: Runtime>(webview: &tauri::Webview<R>, event: DownloadEvent<'_>) -> bool {
    match event {
        DownloadEvent::Requested { destination, .. } => {
            let raw_name = destination
                .file_name()
                .map(|name| name.to_string_lossy().into_owned())
                .unwrap_or_default();
            // Always keep downloads inside the managed download directory, even when the
            // webview supplies an absolute path, directory components or reserved names.
            let download_dir = webview
                .app_handle()
                .path()
                .download_dir()
                .unwrap_or_else(|_| default_download_dir());
            let target = unique_download_path(&download_dir, &raw_name);
            if let Some(parent) = target.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            *destination = target;
            true
        }
        DownloadEvent::Finished { success, .. } => {
            if !success {
                eprintln!("Solune download did not complete successfully");
            }
            true
        }
        _ => true,
    }
}

fn default_download_dir() -> PathBuf {
    if cfg!(target_os = "windows") {
        if let Some(profile) = std::env::var_os("USERPROFILE") {
            return PathBuf::from(profile).join("Downloads");
        }
    } else if let Some(home) = std::env::var_os("HOME") {
        return PathBuf::from(home).join("Downloads");
    }
    std::env::temp_dir()
}

#[derive(Debug, PartialEq, Eq)]
enum NavAction {
    Allow,
    OpenExternal,
    Reconfigure,
    Block,
}

#[derive(Debug, PartialEq, Eq)]
enum NewWindowAction {
    NavigateInApp,
    OpenExternal,
    Block,
}

fn is_local_shell_url(url: &Url) -> bool {
    (url.scheme() == "tauri" && url.host_str() == Some("localhost"))
        || (matches!(url.scheme(), "http" | "https") && url.host_str() == Some("tauri.localhost"))
}

fn is_reconfigure_url(url: &Url) -> bool {
    url.as_str() == RECONFIGURE_URL
}

fn fallback_local_url() -> Url {
    let raw = if cfg!(windows) {
        "http://tauri.localhost/index.html"
    } else {
        "tauri://localhost/index.html"
    };
    Url::parse(raw).expect("static local shell URL must parse")
}

fn reset_url(local_base: &Url) -> Url {
    let mut url = local_base.clone();
    url.set_path("/index.html");
    url.set_query(Some("setup=1"));
    url.set_fragment(None);
    url
}

fn desktop_bridge_script() -> String {
    let version = env!("CARGO_PKG_VERSION");
    format!(
        "(() => {{ if (window.__SOLUNE_SHELL__) return; window.__SOLUNE_SHELL__ = {{ platform: 'tauri', version: '{version}', openSetup: () => {{ window.location.assign('{RECONFIGURE_URL}'); }} }}; }})();"
    )
}

fn classify_navigation(url: &Url, state: &ShellState) -> NavAction {
    if is_reconfigure_url(url) {
        return NavAction::Reconfigure;
    }
    if is_local_shell_url(url) {
        // Remote pages must never navigate back into the privileged local shell (which would let
        // them reset the origin lock); only the menu/bridge reconfigure action clears the active origin.
        let active = match state.active_origin.lock() {
            Ok(guard) => guard,
            Err(_) => return NavAction::Block,
        };
        return if active.is_some() {
            NavAction::Block
        } else {
            NavAction::Allow
        };
    }
    if matches!(url.scheme(), "http" | "https") {
        let origin = url.origin().ascii_serialization();
        let mut active = match state.active_origin.lock() {
            Ok(guard) => guard,
            Err(_) => return NavAction::Block,
        };
        match active.as_deref() {
            None => {
                *active = Some(origin);
                NavAction::Allow
            }
            Some(current) if current == origin => NavAction::Allow,
            Some(_) => NavAction::OpenExternal,
        }
    } else if matches!(url.scheme(), "mailto" | "tel") {
        NavAction::OpenExternal
    } else {
        NavAction::Block
    }
}

fn classify_new_window(url: &Url, state: &ShellState) -> NewWindowAction {
    if matches!(url.scheme(), "http" | "https") {
        let origin = url.origin().ascii_serialization();
        let active = match state.active_origin.lock() {
            Ok(guard) => guard,
            Err(_) => return NewWindowAction::Block,
        };
        return match active.as_deref() {
            Some(current) if current == origin => NewWindowAction::NavigateInApp,
            _ => NewWindowAction::OpenExternal,
        };
    }
    if should_open_external(url) {
        return NewWindowAction::OpenExternal;
    }
    NewWindowAction::Block
}

fn should_open_external(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https" | "mailto" | "tel")
}

fn open_external(url: &Url) {
    let target = url.as_str();
    #[cfg(target_os = "windows")]
    {
        // Use FileProtocolHandler directly (no cmd.exe shell) so URL query metacharacters
        // such as '&' are passed intact and cannot be interpreted as shell commands.
        let _ = std::process::Command::new("rundll32")
            .args(["url.dll,FileProtocolHandler", target])
            .spawn();
    }
    #[cfg(target_os = "macos")]
    {
        let _ = std::process::Command::new("open").arg(target).spawn();
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let _ = std::process::Command::new("xdg-open").arg(target).spawn();
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos", unix)))]
    {
        let _ = target;
    }
}

fn build_menu<R: tauri::Runtime>(app: &tauri::AppHandle<R>) -> tauri::Result<tauri::menu::Menu<R>> {
    let reload = MenuItem::with_id(app, "reload", "刷新页面", true, Some("CmdOrCtrl+R"))?;
    let fullscreen = MenuItem::with_id(
        app,
        "fullscreen",
        "切换全屏",
        true,
        Some(if cfg!(target_os = "macos") {
            "Ctrl+Cmd+F"
        } else {
            "F11"
        }),
    )?;
    let zoom_in = MenuItem::with_id(app, "zoom_in", "放大页面", true, Some("CmdOrCtrl+="))?;
    let zoom_out = MenuItem::with_id(app, "zoom_out", "缩小页面", true, Some("CmdOrCtrl+-"))?;
    let zoom_reset = MenuItem::with_id(app, "zoom_reset", "重置缩放", true, Some("CmdOrCtrl+0"))?;
    let always_on_top =
        CheckMenuItem::with_id(app, ALWAYS_ON_TOP_ID, "窗口置顶", true, false, None::<&str>)?;
    let reconfigure = MenuItem::with_id(app, "reconfigure", "切换服务器…", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出 Solune", true, Some("CmdOrCtrl+Q"))?;
    let submenu = SubmenuBuilder::new(app, "Solune")
        .item(&reload)
        .item(&fullscreen)
        .item(&always_on_top)
        .separator()
        .item(&zoom_in)
        .item(&zoom_out)
        .item(&zoom_reset)
        .separator()
        .item(&reconfigure)
        .separator()
        .item(&quit)
        .build()?;
    // macOS needs Edit menu accelerators for copy/paste/undo to reach the WKWebView.
    let edit = SubmenuBuilder::new(app, "编辑")
        .undo()
        .redo()
        .separator()
        .cut()
        .copy()
        .paste()
        .select_all()
        .build()?;
    MenuBuilder::new(app).item(&submenu).item(&edit).build()
}

fn build_tray_menu<R: tauri::Runtime>(app: &tauri::App<R>) -> tauri::Result<tauri::menu::Menu<R>> {
    let show = MenuItem::with_id(app, "show", "打开主窗口", true, None::<&str>)?;
    let reconfigure = MenuItem::with_id(app, "reconfigure", "切换服务器…", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出 Solune", true, Some("CmdOrCtrl+Q"))?;
    MenuBuilder::new(app)
        .item(&show)
        .item(&reconfigure)
        .separator()
        .item(&quit)
        .build()
}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn navigate_main_window(app: &AppHandle, url: Url) {
    let app_handle = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(window) = app_handle.get_webview_window(WINDOW_LABEL) {
            let _ = window.navigate(url);
        }
    });
}

fn schedule_reconfigure(app: &AppHandle) {
    let state = app.state::<ShellState>();
    state.reset_active_origin();
    let local_base = state
        .local_base
        .lock()
        .ok()
        .and_then(|guard| guard.clone())
        .unwrap_or_else(fallback_local_url);
    let target = reset_url(&local_base);
    let app_handle = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(window) = app_handle.get_webview_window(WINDOW_LABEL) {
            let _ = window.navigate(target);
            let _ = window.unminimize();
            let _ = window.show();
            let _ = window.set_focus();
        }
    });
}

fn quit_app(app: &AppHandle) {
    let state = app.state::<ShellState>();
    if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
        persist_window_state(&window, state.inner());
    }
    state.quitting.store(true, Ordering::SeqCst);
    app.exit(0);
}

fn install_tray(app: &tauri::App) -> bool {
    let menu = match build_tray_menu(app) {
        Ok(menu) => menu,
        Err(error) => {
            eprintln!("failed to build Solune tray menu: {error}");
            return false;
        }
    };
    let mut builder = TrayIconBuilder::with_id("solune-tray")
        .tooltip(format!("{WINDOW_TITLE}（单击显示窗口）"))
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    if let Err(error) = builder.build(app) {
        // A missing tray implementation (e.g. headless session) must not block the app.
        eprintln!("failed to create Solune tray icon: {error}");
        return false;
    }
    true
}

fn main() {
    let app = tauri::Builder::default()
        .manage(ShellState::new())
        // App-wide menu: also installs the custom menu bar on macOS (window `.menu(...)` is ignored there).
        .menu(|app| build_menu(app))
        .on_menu_event(|app, event| match event.id().as_ref() {
            "show" => show_main_window(app),
            "reload" => {
                if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
                    let _ = window.reload();
                }
            }
            "fullscreen" => toggle_fullscreen(app),
            "always_on_top" => toggle_always_on_top(app),
            "zoom_in" => apply_zoom(app, Some(ZOOM_STEP)),
            "zoom_out" => apply_zoom(app, Some(-ZOOM_STEP)),
            "zoom_reset" => apply_zoom(app, None),
            "reconfigure" => schedule_reconfigure(app),
            "quit" => quit_app(app),
            _ => {}
        })
        .setup(|app| {
            let state_path = app
                .path()
                .app_config_dir()
                .ok()
                .map(|dir| dir.join(WINDOW_STATE_FILE));
            if let Ok(mut guard) = app.state::<ShellState>().window_state_path.lock() {
                *guard = state_path.clone();
            }
            let geometry = state_path
                .as_deref()
                .and_then(load_window_geometry)
                .unwrap_or_else(WindowGeometry::defaults);
            {
                let state = app.state::<ShellState>();
                if let Ok(mut zoom) = state.zoom.lock() {
                    *zoom = geometry.zoom;
                }
                if let Ok(mut normal_size) = state.normal_size.lock() {
                    *normal_size = Some((geometry.width, geometry.height));
                };
            }
            let navigation_state = app.state::<ShellState>().inner().clone();
            let new_window_state = app.state::<ShellState>().inner().clone();
            let navigation_app = app.handle().clone();
            let new_window_app = app.handle().clone();
            let builder =
                WebviewWindowBuilder::new(app, WINDOW_LABEL, WebviewUrl::App("index.html".into()))
                    .title(WINDOW_TITLE)
                    .inner_size(geometry.width, geometry.height)
                    .min_inner_size(MIN_WIDTH, MIN_HEIGHT)
                    .resizable(true)
                    .center()
                    .initialization_script(desktop_bridge_script());
            let builder = if geometry.maximized {
                builder.maximized(true)
            } else {
                builder
            };
            let window = builder
                .on_navigation(
                    move |url| match classify_navigation(url, &navigation_state) {
                        NavAction::Allow => true,
                        NavAction::OpenExternal => {
                            open_external(url);
                            false
                        }
                        NavAction::Reconfigure => {
                            schedule_reconfigure(&navigation_app);
                            false
                        }
                        NavAction::Block => false,
                    },
                )
                .on_new_window(move |url, _features| {
                    // Only one privileged webview is kept inside the shell. Same-origin target=_blank
                    // links stay in-app; external links open in the system browser.
                    match classify_new_window(&url, &new_window_state) {
                        NewWindowAction::NavigateInApp => {
                            navigate_main_window(&new_window_app, url)
                        }
                        NewWindowAction::OpenExternal => open_external(&url),
                        NewWindowAction::Block => {}
                    }
                    NewWindowResponse::Deny
                })
                .on_download(|webview, event| handle_download(&webview, event))
                .on_document_title_changed(|window, title| {
                    let title = title.trim();
                    if title.is_empty() {
                        let _ = window.set_title(WINDOW_TITLE);
                    } else if title.contains("Solune") || title.contains("拾光") {
                        let _ = window.set_title(title);
                    } else {
                        let _ = window.set_title(&format!("{title} · Solune 拾光"));
                    }
                })
                .build()?;

            let _ = window.set_zoom(geometry.zoom);
            let local_base = window
                .url()
                .ok()
                .filter(is_local_shell_url)
                .unwrap_or_else(fallback_local_url);
            if let Ok(mut guard) = app.state::<ShellState>().local_base.lock() {
                *guard = Some(local_base);
            }

            // Closing the window hides it to the tray when a tray is available; otherwise allow
            // the close so the window cannot disappear without any way to restore it.
            let tray_installed = install_tray(app);
            let window_to_hide = window.clone();
            let state_for_close = app.state::<ShellState>().inner().clone();
            window.on_window_event(move |event| match event {
                WindowEvent::Resized(_) => record_normal_size(&window_to_hide, &state_for_close),
                WindowEvent::CloseRequested { api, .. } => {
                    persist_window_state(&window_to_hide, &state_for_close);
                    if tray_installed && !state_for_close.quitting.load(Ordering::SeqCst) {
                        api.prevent_close();
                        let _ = window_to_hide.hide();
                    }
                }
                _ => {}
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Solune desktop shell");

    app.run(|app_handle, event| {
        #[cfg(target_os = "macos")]
        {
            // Clicking the Dock icon should restore a window that was hidden to the tray.
            if let tauri::RunEvent::Reopen {
                has_visible_windows,
                ..
            } = event
            {
                if !has_visible_windows {
                    show_main_window(app_handle);
                }
            }
        }
        #[cfg(not(target_os = "macos"))]
        {
            let _ = (app_handle, event);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(value: &str) -> Url {
        Url::parse(value).expect("test URL must parse")
    }

    #[test]
    fn local_shell_urls_are_recognized_without_matching_local_servers() {
        assert!(is_local_shell_url(&parse("tauri://localhost/index.html")));
        assert!(is_local_shell_url(&parse(
            "http://tauri.localhost/index.html"
        )));
        assert!(!is_local_shell_url(&parse("http://localhost:8000/")));
        assert!(!is_local_shell_url(&parse("https://media.example.com/")));
        assert!(!is_local_shell_url(&parse(
            "tauri://evil.example/index.html"
        )));
        assert!(!is_local_shell_url(&parse(
            "http://tauri.localhost.evil.example/"
        )));
    }

    #[test]
    fn normal_window_size_rejects_minimized_placeholder_dimensions() {
        assert!(is_usable_normal_size(MIN_WIDTH, MIN_HEIGHT));
        assert!(is_usable_normal_size(DEFAULT_WIDTH, DEFAULT_HEIGHT));
        assert!(!is_usable_normal_size(0.0, 0.0));
        assert!(!is_usable_normal_size(MIN_WIDTH - 1.0, DEFAULT_HEIGHT));
        assert!(!is_usable_normal_size(DEFAULT_WIDTH, MIN_HEIGHT - 1.0));
        assert!(!is_usable_normal_size(f64::NAN, DEFAULT_HEIGHT));
        assert!(!is_usable_normal_size(DEFAULT_WIDTH, f64::INFINITY));
        assert!(!is_usable_normal_size(
            MAX_WINDOW_DIMENSION + 1.0,
            DEFAULT_HEIGHT
        ));
    }

    #[test]
    fn effective_geometry_size_replaces_minimized_or_placeholder_dimensions() {
        let normal = Some((1600.0, 1000.0));
        assert_eq!(
            effective_geometry_size(false, false, true, (0.0, 0.0), normal),
            (1600.0, 1000.0)
        );
        assert_eq!(
            effective_geometry_size(false, false, false, (960.0, 640.0), normal),
            (960.0, 640.0)
        );
        assert_eq!(
            effective_geometry_size(true, false, false, (2560.0, 1440.0), normal),
            (1600.0, 1000.0)
        );
        assert_eq!(
            effective_geometry_size(false, true, false, (2560.0, 1440.0), normal),
            (1600.0, 1000.0)
        );
        assert_eq!(
            effective_geometry_size(false, false, true, (0.0, 0.0), None),
            (DEFAULT_WIDTH, DEFAULT_HEIGHT)
        );
    }

    #[test]
    fn first_remote_origin_is_locked_and_other_origins_are_external() {
        let state = ShellState::new();
        let server = parse("https://media.example.com");
        assert_eq!(classify_navigation(&server, &state), NavAction::Allow);
        assert_eq!(
            classify_navigation(&parse("https://media.example.com/item/42?tab=info"), &state),
            NavAction::Allow
        );
        assert_eq!(
            classify_navigation(&parse("https://other.example.org/"), &state),
            NavAction::OpenExternal
        );
        // Rejected navigation must not replace the active server origin.
        assert_eq!(
            classify_navigation(&parse("https://media.example.com/login"), &state),
            NavAction::Allow
        );
    }

    #[test]
    fn remote_page_cannot_reset_origin_lock_by_navigating_to_local_shell() {
        let state = ShellState::new();
        assert_eq!(
            classify_navigation(&parse("https://old.example.com/"), &state),
            NavAction::Allow
        );
        assert_eq!(
            classify_navigation(&parse("tauri://localhost/index.html?setup=1"), &state),
            NavAction::Block
        );
        assert_eq!(
            classify_navigation(&parse("https://new.example.com/"), &state),
            NavAction::OpenExternal
        );
        // Only the explicit reconfigure action clears the lock and returns to the setup page.
        assert_eq!(
            classify_navigation(&parse(RECONFIGURE_URL), &state),
            NavAction::Reconfigure
        );
        state.reset_active_origin();
        assert_eq!(
            classify_navigation(&parse("tauri://localhost/index.html?setup=1"), &state),
            NavAction::Allow
        );
        assert_eq!(
            classify_navigation(&parse("https://new.example.com/"), &state),
            NavAction::Allow
        );
    }

    #[test]
    fn unsupported_schemes_are_blocked_and_messaging_links_are_external() {
        let state = ShellState::new();
        assert_eq!(
            classify_navigation(&parse("file:///etc/passwd"), &state),
            NavAction::Block
        );
        assert_eq!(
            classify_navigation(&parse("javascript:alert(1)"), &state),
            NavAction::Block
        );
        assert_eq!(
            classify_navigation(&parse("mailto:admin@example.com"), &state),
            NavAction::OpenExternal
        );
        assert_eq!(
            classify_navigation(&parse("tel:+8613800138000"), &state),
            NavAction::OpenExternal
        );
    }

    #[test]
    fn reset_url_returns_to_bundled_setup_page() {
        let base = parse("tauri://localhost/index.html?foo=1#fragment");
        assert_eq!(
            reset_url(&base).as_str(),
            "tauri://localhost/index.html?setup=1"
        );
        let windows = parse("http://tauri.localhost/");
        assert_eq!(
            reset_url(&windows).as_str(),
            "http://tauri.localhost/index.html?setup=1"
        );
    }

    #[test]
    fn same_origin_new_windows_stay_in_app_and_other_schemes_are_handled_safely() {
        let state = ShellState::new();
        assert_eq!(
            classify_new_window(&parse("https://media.example.com/admin/"), &state),
            NewWindowAction::OpenExternal
        );
        assert_eq!(
            classify_navigation(&parse("https://media.example.com/"), &state),
            NavAction::Allow
        );
        assert_eq!(
            classify_new_window(&parse("https://media.example.com/"), &state),
            NewWindowAction::NavigateInApp
        );
        assert_eq!(
            classify_new_window(&parse("https://other.example.org/docs"), &state),
            NewWindowAction::OpenExternal
        );
        assert_eq!(
            classify_new_window(&parse("mailto:admin@example.com"), &state),
            NewWindowAction::OpenExternal
        );
        assert_eq!(
            classify_new_window(&parse("file:///etc/passwd"), &state),
            NewWindowAction::Block
        );
        assert!(should_open_external(&parse("tel:+8613800138000")));
        assert!(!should_open_external(&parse("javascript:alert(1)")));
    }

    #[test]
    fn desktop_bridge_script_exposes_reconfigure_platform_and_version() {
        let script = desktop_bridge_script();
        assert!(script.contains("platform: 'tauri'"));
        assert!(script.contains(RECONFIGURE_URL));
        assert!(script.contains("openSetup"));
        assert!(script.contains(env!("CARGO_PKG_VERSION")));
    }

    #[test]
    fn window_geometry_round_trips_and_sanitizes_unsafe_values() {
        let saved = WindowGeometry {
            width: 1440.0,
            height: 900.0,
            maximized: true,
            zoom: 1.2,
        };
        assert_eq!(WindowGeometry::parse(&saved.serialize()), Some(saved));
        assert_eq!(
            WindowGeometry::parse("1440 900 true"),
            Some(WindowGeometry {
                width: 1440.0,
                height: 900.0,
                maximized: true,
                zoom: DEFAULT_ZOOM,
            })
        );
        assert_eq!(WindowGeometry::parse("1440 900 1 1.2"), Some(saved));

        let tiny = WindowGeometry::parse("320 200 0").expect("clamped geometry");
        assert_eq!(tiny.width, MIN_WIDTH);
        assert_eq!(tiny.height, MIN_HEIGHT);
        assert!(!tiny.maximized);
        assert_eq!(tiny.zoom, DEFAULT_ZOOM);

        let huge = WindowGeometry::parse("99999 99999 1 99").expect("clamped geometry");
        assert_eq!(huge.width, MAX_WINDOW_DIMENSION);
        assert_eq!(huge.height, MAX_WINDOW_DIMENSION);
        assert!(huge.maximized);
        assert_eq!(huge.zoom, MAX_ZOOM);

        let non_finite = WindowGeometry {
            width: f64::NAN,
            height: f64::INFINITY,
            maximized: false,
            zoom: f64::NAN,
        }
        .sanitized();
        assert_eq!(non_finite.width, DEFAULT_WIDTH);
        assert_eq!(non_finite.height, DEFAULT_HEIGHT);
        assert_eq!(non_finite.zoom, DEFAULT_ZOOM);

        assert_eq!(WindowGeometry::parse(""), None);
        assert_eq!(WindowGeometry::parse("1280 820 maybe"), None);
        assert_eq!(WindowGeometry::parse("1280 820 1 1.0 extra"), None);
        assert_eq!(WindowGeometry::parse("1280 820 1 not-a-zoom"), None);
    }

    #[test]
    fn window_geometry_file_helpers_ignore_missing_or_bad_state() {
        let dir = std::env::temp_dir().join(format!("solune-window-state-{}", std::process::id()));
        let path = dir.join(WINDOW_STATE_FILE);
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(load_window_geometry(&path), None);

        let geometry = WindowGeometry {
            width: 1600.0,
            height: 1000.0,
            maximized: true,
            zoom: 0.8,
        };
        save_window_geometry(&path, geometry);
        assert_eq!(load_window_geometry(&path), Some(geometry));
        let legacy = WindowGeometry {
            width: 1200.0,
            height: 800.0,
            maximized: false,
            zoom: DEFAULT_ZOOM,
        };
        std::fs::write(&path, "1200 800 0\n").expect("write legacy state");
        assert_eq!(load_window_geometry(&path), Some(legacy));

        std::fs::write(&path, "broken state").expect("write broken state");
        assert_eq!(load_window_geometry(&path), None);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn zoom_steps_clamp_to_supported_range() {
        assert!((next_zoom(1.0, ZOOM_STEP) - 1.1).abs() < f64::EPSILON);
        assert!((next_zoom(1.0, -ZOOM_STEP) - 0.9).abs() < f64::EPSILON);
        assert_eq!(next_zoom(MAX_ZOOM, ZOOM_STEP), MAX_ZOOM);
        assert_eq!(next_zoom(MIN_ZOOM, -ZOOM_STEP), MIN_ZOOM);
        assert!((next_zoom(1.04, 0.0) - 1.0).abs() < f64::EPSILON);
        assert_eq!(next_zoom(f64::NAN, ZOOM_STEP), 1.1);
        assert_eq!(normal_zoom(f64::INFINITY), DEFAULT_ZOOM);
    }

    #[test]
    fn download_fallback_directory_prefers_user_downloads() {
        let dir = default_download_dir();
        assert!(dir.is_absolute());
        assert!(dir.ends_with("Downloads") || dir == std::env::temp_dir());
    }

    #[test]
    fn download_names_are_sanitized_and_collisions_are_numbered() {
        assert_eq!(
            sanitize_download_name("solune-poster.jpg"),
            "solune-poster.jpg"
        );
        assert_eq!(sanitize_download_name("../../etc/passwd"), "etcpasswd");
        assert_eq!(sanitize_download_name(" ... "), "solune-download");
        assert_eq!(sanitize_download_name("CON.jpg"), "_CON.jpg");
        assert_eq!(sanitize_download_name("nul"), "_nul");
        assert_eq!(sanitize_download_name("console.jpg"), "console.jpg");
        assert_eq!(
            sanitize_download_name(&"x".repeat(200)).chars().count(),
            120
        );
        assert!(!sanitize_download_name("a\u{0}b:c*d?.json").contains(':'));
        assert_eq!(
            sanitize_download_name(&format!("{}.jpg", "a".repeat(119))),
            "a".repeat(119)
        );
        assert_eq!(
            sanitize_download_name(&format!("{} .jpg", "a".repeat(119))),
            "a".repeat(119)
        );
        assert!(!sanitize_download_name(&format!("{} .jpg", "b".repeat(119))).ends_with(' '));

        let dir =
            std::env::temp_dir().join(format!("solune-download-state-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).expect("create temp download dir");
        let first = unique_download_path(&dir, "poster.jpg");
        assert_eq!(
            first.file_name().and_then(|name| name.to_str()),
            Some("poster.jpg")
        );
        std::fs::write(&first, "existing").expect("seed first download");
        let second = unique_download_path(&dir, "poster.jpg");
        assert_eq!(
            second.file_name().and_then(|name| name.to_str()),
            Some("poster (1).jpg")
        );
        std::fs::write(&second, "existing").expect("seed second download");
        let third = unique_download_path(&dir, "poster.jpg");
        assert_eq!(
            third.file_name().and_then(|name| name.to_str()),
            Some("poster (2).jpg")
        );

        let archive = unique_download_path(&dir, "archive.tar.gz");
        assert_eq!(
            archive.file_name().and_then(|name| name.to_str()),
            Some("archive.tar.gz")
        );
        std::fs::write(&archive, "existing").expect("seed archive download");
        let archive_next = unique_download_path(&dir, "archive.tar.gz");
        assert_eq!(
            archive_next.file_name().and_then(|name| name.to_str()),
            Some("archive.tar (1).gz")
        );
        let fallback = unique_download_path(&dir, "../CON");
        assert_eq!(
            fallback.file_name().and_then(|name| name.to_str()),
            Some("_CON")
        );
        let _ = std::fs::remove_dir_all(&dir);
    }
}
