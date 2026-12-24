// Prevents an additional console window on Windows in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tauri::menu::{MenuBuilder, MenuItem, SubmenuBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};

const WINDOW_LABEL: &str = "main";
const WINDOW_TITLE: &str = "Solune · 拾光";
const RECONFIGURE_URL: &str = "https://solune.invalid/reconfigure";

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
}

impl ShellState {
    fn new() -> Self {
        Self::default()
    }

    fn reset_active_origin(&self) {
        if let Ok(mut active) = self.active_origin.lock() {
            *active = None;
        }
    }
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
    url.scheme() == "tauri"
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

fn build_menu<R: tauri::Runtime>(app: &tauri::App<R>) -> tauri::Result<tauri::menu::Menu<R>> {
    let reload = MenuItem::with_id(app, "reload", "刷新页面", true, Some("CmdOrCtrl+R"))?;
    let reconfigure = MenuItem::with_id(app, "reconfigure", "切换服务器…", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出 Solune", true, Some("CmdOrCtrl+Q"))?;
    let submenu = SubmenuBuilder::new(app, "Solune")
        .item(&reload)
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
        .on_menu_event(|app, event| match event.id().as_ref() {
            "show" => show_main_window(app),
            "reload" => {
                if let Some(window) = app.get_webview_window(WINDOW_LABEL) {
                    let _ = window.reload();
                }
            }
            "reconfigure" => schedule_reconfigure(app),
            "quit" => quit_app(app),
            _ => {}
        })
        .setup(|app| {
            let menu = build_menu(app)?;
            let navigation_state = app.state::<ShellState>().inner().clone();
            let new_window_state = app.state::<ShellState>().inner().clone();
            let navigation_app = app.handle().clone();
            let new_window_app = app.handle().clone();
            let window =
                WebviewWindowBuilder::new(app, WINDOW_LABEL, WebviewUrl::App("index.html".into()))
                    .title(WINDOW_TITLE)
                    .inner_size(1280.0, 820.0)
                    .min_inner_size(960.0, 640.0)
                    .resizable(true)
                    .center()
                    .menu(menu)
                    .initialization_script(desktop_bridge_script())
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
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    if tray_installed && !state_for_close.quitting.load(Ordering::SeqCst) {
                        api.prevent_close();
                        let _ = window_to_hide.hide();
                    }
                }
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
}
