#!/usr/bin/env bash
# Solune (拾光) one-line online installer for Linux servers.
#
# Quick install (Docker, default):
#   curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
#
# Quick install (PyPI / GitHub Release wheel + systemd):
#   curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd
#
# Docker mode installs Docker Engine + Compose if missing, creates a persistent deployment under
# /opt/solune (data/, media/, compose.yaml, .env, app.env), pulls the official GHCR image, starts
# the container and waits for /healthz. Systemd mode installs ffmpeg, uv + managed Python 3.13,
# a virtualenv, the solune package (PyPI or GitHub Release wheel) and a systemd service. Re-running
# it upgrades while preserving data, media and application configuration.
set -Eeuo pipefail

SCRIPT_URL="${SOLUNE_INSTALL_SCRIPT_URL:-https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh}"
DEFAULT_INSTALL_DIR="/opt/solune"
DEFAULT_IMAGE_REPO="ghcr.io/thzxxart/solune"
DEFAULT_PORT="8000"
DEFAULT_SITE_NAME="拾光"
CONTAINER_UID="10001"
CONTAINER_GID="10001"
SERVICE_NAME="solune"
SERVICE_USER="solune"
SERVICE_GROUP="solune"
SYSTEMD_UNIT_FILE="/etc/systemd/system/solune.service"

INSTALL_DIR=""
PORT=""
DATA_DIR=""
MEDIA_DIR=""
VERSION=""
IMAGE=""
SITE_NAME=""
MODE=""
SOURCE=""
INDEX_URL=""
DRY_RUN="${SOLUNE_DRY_RUN:-0}"
RECONFIGURE="${SOLUNE_RECONFIGURE:-0}"
UNINSTALL=0
WAIT_SECONDS="${SOLUNE_WAIT_SECONDS:-90}"
TMP_DIR=""
COMPOSE_CMD=()
UV_BIN=""
INSTALLED_VERSION=""
WHEEL_FILE=""
PACKAGE_ARGS=()

cleanup() {
  if [ -n "$TMP_DIR" ] && [ -d "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

info() {
  printf '[solune] %s\n' "$*"
}

warn() {
  printf '[solune] 警告：%s\n' "$*" >&2
}

die() {
  printf '[solune] 错误：%s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Solune (拾光) 一键在线安装脚本

用法：
  # Docker 模式（默认，镜像内置 ffmpeg / 双前端 / 21 个官方插件）
  curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
  # PyPI + systemd 模式（裸机，自动安装 ffmpeg / uv / Python 3.13 / venv / systemd 服务）
  curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd
  # GitHub Release wheel + systemd（固定版本）
  curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd --source release --version 0.1.14
  curl -fsSL .../install.sh | sudo bash -s -- [选项]

选项：
  --mode MODE        docker（默认，自动装 Docker + 官方镜像）或 systemd（裸机 systemd 服务）
  --source SRC       systemd 模式的 Solune 来源：pypi（默认，PyPI 最新或 --version 指定版本）
                     或 release（GitHub Release wheel；依赖仍从 PyPI / --index-url 安装）
  --index-url URL    systemd 模式使用 PyPI 镜像源（如 https://pypi.tuna.tsinghua.edu.cn/simple）
  --dir DIR          安装目录（默认 /opt/solune；systemd 模式存放 venv / python / app.env）
  --port PORT        Web 端口（默认 8000；systemd 模式以非 root 用户运行，需 1024-65535）
  --version TAG      Docker 镜像标签或 systemd 包版本（默认最新；如 0.1.14）
  --image IMAGE      仅 Docker 模式：完整镜像地址（默认 ghcr.io/thzxxart/solune:<version>）
  --data-dir DIR     数据目录（默认 <安装目录>/data）
  --media-dir DIR    媒体目录（默认 <安装目录>/media；Docker 只读挂载到 /media）
  --site-name NAME   站点名称（默认 拾光）
  --reconfigure      重新生成 app.env（会覆盖手工修改；默认保留已有配置）
  --uninstall        停止并移除容器或 systemd 服务与安装器生成的配置（保留数据与媒体目录）
  --dry-run          只生成配置并显示将要执行的操作，不安装依赖 / 不拉取镜像 / 不启动服务（非 root 需指定可写的 --dir）
  -h, --help         显示本帮助

常用环境变量：
  SOLUNE_MODE / SOLUNE_SOURCE / SOLUNE_INDEX_URL / SOLUNE_PORT / SOLUNE_DATA_DIR / SOLUNE_MEDIA_DIR
  SOLUNE_VERSION / SOLUNE_IMAGE / SOLUNE_SITE_NAME / SOLUNE_BASE_PATH / SOLUNE_SECRET_KEY / SOLUNE_ALLOW_REGISTRATION
  SOLUNE_ADMIN_USERNAME + SOLUNE_ADMIN_PASSWORD（可选：启动前自动创建管理员）
  SOLUNE_RECONFIGURE=1 / SOLUNE_WAIT_SECONDS=90
  其余 SOLUNE_* 环境变量在首次安装时写入 <安装目录>/app.env 并传入服务。
EOF
}

validate_port() {
  local value="$1"
  if ! [[ "$value" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$value" -gt 65535 ]; then
    die "端口必须是 1-65535 之间的整数：$value"
  fi
}

validate_abs_dir() {
  local label="$1" value="$2"
  case "$value" in
    /*) ;;
    *) die "${label} 必须是绝对路径：$value" ;;
  esac
  if [ "$value" = "/" ]; then
    die "${label} 不能是根目录 /"
  fi
  case "$value" in
    *$'\n'*|*$'\r'*) die "${label} 不能包含换行符" ;;
  esac
}

validate_image() {
  local value="$1"
  if [ -z "$value" ] || ! [[ "$value" =~ ^[A-Za-z0-9][A-Za-z0-9._/:@-]*$ ]]; then
    die "镜像地址不合法：$value"
  fi
}

validate_single_line() {
  local label="$1" value="$2"
  case "$value" in
    *$'\n'*|*$'\r'*) die "${label} 不能包含换行符" ;;
  esac
}

validate_no_whitespace() {
  local label="$1" value="$2"
  case "$value" in
    *[[:space:]]*) die "${label} 不能包含空白字符（systemd 单元路径要求）：$value" ;;
  esac
}

validate_systemd_version() {
  local value="$1"
  if [ -n "$value" ] && ! [[ "$value" =~ ^[0-9]+\.[0-9]+\.[0-9]+[0-9A-Za-z.+-]*$ ]]; then
    die "systemd 模式的版本号不合法：$value（示例：0.1.14）"
  fi
}

validate_index_url() {
  local value="$1"
  if [ -n "$value" ] && ! [[ "$value" =~ ^https?://[^[:space:]]+$ ]]; then
    die "PyPI 索引地址不合法：$value（需以 http:// 或 https:// 开头）"
  fi
}

read_env_value() {
  local file="$1" key="$2" value=""
  [ -f "$file" ] || return 0
  value="$(awk -v key="$key" '
    index($0, key "=") == 1 { value = substr($0, length(key) + 2) }
    END { printf "%s", value }
  ' "$file")"
  value="${value%$'\r'}"
  case "$value" in
    \"*\") value="${value#\"}"; value="${value%\"}" ;;
    \'*\') value="${value#\'}"; value="${value%\'}" ;;
  esac
  printf '%s' "$value"
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --mode)
        [ "$#" -ge 2 ] || die "--mode 需要一个参数"
        MODE="$2"
        shift 2
        ;;
      --mode=*)
        MODE="${1#*=}"
        shift
        ;;
      --source)
        [ "$#" -ge 2 ] || die "--source 需要一个参数"
        SOURCE="$2"
        shift 2
        ;;
      --source=*)
        SOURCE="${1#*=}"
        shift
        ;;
      --index-url)
        [ "$#" -ge 2 ] || die "--index-url 需要一个参数"
        INDEX_URL="$2"
        shift 2
        ;;
      --index-url=*)
        INDEX_URL="${1#*=}"
        shift
        ;;
      --dir)
        [ "$#" -ge 2 ] || die "--dir 需要一个参数"
        INSTALL_DIR="$2"
        shift 2
        ;;
      --dir=*)
        INSTALL_DIR="${1#*=}"
        shift
        ;;
      --port)
        [ "$#" -ge 2 ] || die "--port 需要一个参数"
        PORT="$2"
        shift 2
        ;;
      --port=*)
        PORT="${1#*=}"
        shift
        ;;
      --version)
        [ "$#" -ge 2 ] || die "--version 需要一个参数"
        VERSION="$2"
        shift 2
        ;;
      --version=*)
        VERSION="${1#*=}"
        shift
        ;;
      --image)
        [ "$#" -ge 2 ] || die "--image 需要一个参数"
        IMAGE="$2"
        shift 2
        ;;
      --image=*)
        IMAGE="${1#*=}"
        shift
        ;;
      --data-dir)
        [ "$#" -ge 2 ] || die "--data-dir 需要一个参数"
        DATA_DIR="$2"
        shift 2
        ;;
      --data-dir=*)
        DATA_DIR="${1#*=}"
        shift
        ;;
      --media-dir)
        [ "$#" -ge 2 ] || die "--media-dir 需要一个参数"
        MEDIA_DIR="$2"
        shift 2
        ;;
      --media-dir=*)
        MEDIA_DIR="${1#*=}"
        shift
        ;;
      --site-name)
        [ "$#" -ge 2 ] || die "--site-name 需要一个参数"
        SITE_NAME="$2"
        shift 2
        ;;
      --site-name=*)
        SITE_NAME="${1#*=}"
        shift
        ;;
      --reconfigure)
        RECONFIGURE=1
        shift
        ;;
      --uninstall)
        UNINSTALL=1
        shift
        ;;
      --dry-run)
        DRY_RUN=1
        shift
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        die "未知参数：$1（使用 --help 查看用法）"
        ;;
    esac
  done
}

resolve_install_paths() {
  if [ -z "$INSTALL_DIR" ]; then
    INSTALL_DIR="${SOLUNE_INSTALL_DIR:-$DEFAULT_INSTALL_DIR}"
  fi
  validate_abs_dir "安装目录" "$INSTALL_DIR"
  INSTALL_DIR="${INSTALL_DIR%/}"
  [ -n "$INSTALL_DIR" ] || die "安装目录不能是根目录 /"
  HOST_ENV="$INSTALL_DIR/.env"
  APP_ENV="$INSTALL_DIR/app.env"
  COMPOSE_FILE="$INSTALL_DIR/compose.yaml"
  VENV_DIR="$INSTALL_DIR/venv"
  PYTHON_DIR="$INSTALL_DIR/python"
  UNIT_PREVIEW="$INSTALL_DIR/solune.service"

  local existing_mode existing_source existing_index existing_image
  local existing_port existing_data existing_media
  existing_mode="$(read_env_value "$HOST_ENV" SOLUNE_MODE)"
  existing_source="$(read_env_value "$HOST_ENV" SOLUNE_SOURCE)"
  existing_index="$(read_env_value "$HOST_ENV" SOLUNE_INDEX_URL)"
  existing_image="$(read_env_value "$HOST_ENV" SOLUNE_IMAGE)"
  existing_port="$(read_env_value "$HOST_ENV" SOLUNE_PORT)"
  existing_data="$(read_env_value "$HOST_ENV" SOLUNE_DATA_DIR)"
  existing_media="$(read_env_value "$HOST_ENV" SOLUNE_MEDIA_DIR)"
  if [ -z "$existing_mode" ] && { [ -n "$existing_image" ] || [ -f "$COMPOSE_FILE" ]; }; then
    existing_mode="docker"
  fi

  if [ -z "$MODE" ]; then
    MODE="${SOLUNE_MODE:-}"
  fi
  if [ -z "$MODE" ]; then
    MODE="${existing_mode:-docker}"
  fi
  case "$MODE" in
    docker|systemd) ;;
    *) die "不支持的安装模式：$MODE（可选 docker / systemd）" ;;
  esac
  if [ -n "$existing_mode" ] && [ "$existing_mode" != "$MODE" ]; then
    die "检测到已有 ${existing_mode} 模式安装（$HOST_ENV），不能直接切换为 ${MODE}；请先使用 --uninstall 卸载后再安装"
  fi

  if [ -z "$SOURCE" ]; then
    SOURCE="${SOLUNE_SOURCE:-}"
  fi
  if [ -z "$SOURCE" ]; then
    SOURCE="${existing_source:-pypi}"
  fi
  case "$SOURCE" in
    pypi|release) ;;
    *) die "不支持的安装来源：$SOURCE（可选 pypi / release）" ;;
  esac

  if [ -z "$INDEX_URL" ]; then
    INDEX_URL="${SOLUNE_INDEX_URL:-}"
  fi
  if [ -z "$INDEX_URL" ]; then
    INDEX_URL="${existing_index:-}"
  fi
  validate_index_url "$INDEX_URL"

  if [ -z "$PORT" ]; then
    PORT="${SOLUNE_PORT:-${existing_port:-$DEFAULT_PORT}}"
  fi
  if [ -z "$DATA_DIR" ]; then
    DATA_DIR="${SOLUNE_DATA_DIR:-${existing_data:-$INSTALL_DIR/data}}"
  fi
  if [ -z "$MEDIA_DIR" ]; then
    MEDIA_DIR="${SOLUNE_MEDIA_DIR:-${existing_media:-$INSTALL_DIR/media}}"
  fi
  if [ -z "$VERSION" ]; then
    VERSION="${SOLUNE_VERSION:-}"
  fi
  if [ -z "$IMAGE" ]; then
    IMAGE="${SOLUNE_IMAGE:-}"
  fi
  if [ -z "$SITE_NAME" ]; then
    SITE_NAME="${SOLUNE_SITE_NAME:-}"
  fi

  validate_port "$PORT"
  validate_abs_dir "数据目录" "$DATA_DIR"
  validate_abs_dir "媒体目录" "$MEDIA_DIR"
  validate_single_line "站点名称" "$SITE_NAME"
  DATA_DIR="${DATA_DIR%/}"
  MEDIA_DIR="${MEDIA_DIR%/}"
  if [ -z "$DATA_DIR" ] || [ -z "$MEDIA_DIR" ]; then
    die "数据目录与媒体目录不能是根目录 /"
  fi
  if [ "$DATA_DIR" = "$MEDIA_DIR" ]; then
    die "数据目录与媒体目录不能相同：$DATA_DIR"
  fi
  if ! [[ "$WAIT_SECONDS" =~ ^[1-9][0-9]{0,3}$ ]] || [ "$WAIT_SECONDS" -gt 3600 ]; then
    die "SOLUNE_WAIT_SECONDS 必须是 1-3600 之间的整数：$WAIT_SECONDS"
  fi

  if [ "$MODE" = "docker" ]; then
    if [ "$SOURCE" != "pypi" ]; then
      die "--source 仅适用于 systemd 模式（Docker 模式使用 --image / --version）"
    fi
    if [ -n "$INDEX_URL" ]; then
      die "--index-url 仅适用于 systemd 模式"
    fi
    if [ -z "$IMAGE" ]; then
      if [ -n "$VERSION" ]; then
        IMAGE="${DEFAULT_IMAGE_REPO}:${VERSION}"
      else
        IMAGE="${DEFAULT_IMAGE_REPO}:latest"
      fi
    fi
    validate_image "$IMAGE"
  else
    if [ -n "$IMAGE" ]; then
      die "--image 仅适用于 Docker 模式（systemd 模式使用 --source / --version）"
    fi
    if [ "$VERSION" = "latest" ]; then
      VERSION=""
    fi
    validate_systemd_version "$VERSION"
    if [ "$PORT" -lt 1024 ]; then
      die "systemd 模式以非 root 用户 ${SERVICE_USER} 运行，端口需在 1024-65535 之间（低端口请用反向代理转发）：$PORT"
    fi
    validate_no_whitespace "安装目录" "$INSTALL_DIR"
    validate_no_whitespace "数据目录" "$DATA_DIR"
  fi
}

require_root() {
  if [ "$DRY_RUN" = "1" ]; then
    return 0
  fi
  if [ "$(id -u)" -ne 0 ]; then
    die "请使用 root 运行（例如：curl -fsSL ${SCRIPT_URL} | sudo bash）"
  fi
}

detect_os() {
  case "$(uname -s)" in
    Linux) ;;
    *) die "一键安装脚本仅支持 Linux（当前：$(uname -s)）；Windows / macOS 请使用 Docker Desktop 或参考 docs/部署指南.md" ;;
  esac
  case "$(uname -m)" in
    x86_64|amd64|aarch64|arm64) ;;
    *) warn "当前 CPU 架构 $(uname -m) 可能没有官方镜像；可通过 --image 指定自建镜像" ;;
  esac
}

install_packages() {
  [ "$#" -gt 0 ] || return 0
  if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq &&
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@"
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q "$@"
  elif command -v yum >/dev/null 2>&1; then
    yum install -y -q "$@"
  elif command -v pacman >/dev/null 2>&1; then
    pacman -Sy --noconfirm --needed "$@"
  elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install -y "$@"
  elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache "$@"
  else
    return 1
  fi
}

ensure_base_tools() {
  local missing=()
  if ! command -v curl >/dev/null 2>&1; then
    missing+=(curl)
  fi
  if [ ! -f /etc/ssl/certs/ca-certificates.crt ] && [ ! -f /etc/pki/tls/certs/ca-bundle.crt ] && [ ! -f /etc/ssl/cert.pem ]; then
    missing+=(ca-certificates)
  fi
  if [ "${#missing[@]}" -gt 0 ]; then
    info "正在安装基础工具：${missing[*]}"
    install_packages "${missing[@]}" || die "无法自动安装 ${missing[*]}，请先手动安装后重试"
  fi
  command -v curl >/dev/null 2>&1 || die "缺少 curl，无法继续安装"
}

install_docker_from_distro() {
  if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq &&
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends docker.io
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q docker || dnf install -y -q moby-engine
  elif command -v yum >/dev/null 2>&1; then
    yum install -y -q docker || yum install -y -q docker-ce
  elif command -v pacman >/dev/null 2>&1; then
    pacman -Sy --noconfirm --needed docker
  elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install -y docker
  elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache docker
  else
    return 1
  fi
}

install_docker() {
  info "未检测到 Docker，正在自动安装 Docker Engine（官方脚本）…"
  TMP_DIR="$(mktemp -d)"
  local installed=0
  if curl -fsSL --connect-timeout 20 --max-time 120 https://get.docker.com -o "$TMP_DIR/get-docker.sh"; then
    if sh "$TMP_DIR/get-docker.sh"; then
      installed=1
    else
      warn "Docker 官方安装脚本执行失败，尝试使用系统软件源安装"
    fi
  else
    warn "无法下载 get.docker.com（网络受限？），尝试使用系统软件源安装"
  fi
  rm -rf "$TMP_DIR"
  TMP_DIR=""
  if [ "$installed" != "1" ] || ! command -v docker >/dev/null 2>&1; then
    info "正在通过系统软件源安装 Docker…"
    if ! install_docker_from_distro; then
      die "Docker 自动安装失败，请手动安装 Docker Engine（https://docs.docker.com/engine/install/）后重新运行本脚本"
    fi
  fi
  command -v docker >/dev/null 2>&1 || die "Docker 安装失败：未找到 docker 命令"
}

start_docker_daemon() {
  if docker info >/dev/null 2>&1; then
    return 0
  fi
  info "正在启动 Docker 服务…"
  if command -v systemctl >/dev/null 2>&1; then
    systemctl enable --now docker >/dev/null 2>&1 || true
  fi
  if ! docker info >/dev/null 2>&1 && command -v service >/dev/null 2>&1; then
    service docker start >/dev/null 2>&1 || true
  fi
  local i
  for ((i = 1; i <= 20; i++)); do
    if docker info >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  die "Docker 服务未能启动。请确认系统支持 systemd / service 并手动启动 Docker（systemctl start docker）后重试"
}

install_compose_binary() {
  local arch
  case "$(uname -m)" in
    x86_64|amd64) arch="x86_64" ;;
    aarch64|arm64) arch="aarch64" ;;
    armv7l) arch="armv7" ;;
    *) die "不支持的 CPU 架构：$(uname -m)" ;;
  esac
  local plugin_dir="/usr/local/lib/docker/cli-plugins"
  mkdir -p "$plugin_dir"
  info "正在下载 Docker Compose v2 插件…"
  if ! curl -fsSL --connect-timeout 20 --max-time 180 \
    "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${arch}" \
    -o "$plugin_dir/docker-compose"; then
    rm -f "$plugin_dir/docker-compose"
    return 1
  fi
  chmod +x "$plugin_dir/docker-compose"
}

ensure_compose() {
  if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
    return 0
  fi
  if command -v docker-compose >/dev/null 2>&1 && docker-compose version 2>/dev/null | grep -q 'v2\.'; then
    COMPOSE_CMD=(docker-compose)
    return 0
  fi
  info "未检测到 Docker Compose v2，正在自动安装…"
  if command -v apt-get >/dev/null 2>&1; then
    install_packages docker-compose-plugin >/dev/null 2>&1 || install_packages docker-compose-v2 >/dev/null 2>&1 || true
  elif command -v dnf >/dev/null 2>&1 || command -v yum >/dev/null 2>&1; then
    install_packages docker-compose-plugin >/dev/null 2>&1 || true
  elif command -v pacman >/dev/null 2>&1; then
    install_packages docker-compose >/dev/null 2>&1 || true
  elif command -v apk >/dev/null 2>&1; then
    install_packages docker-cli-compose >/dev/null 2>&1 || true
  elif command -v zypper >/dev/null 2>&1; then
    install_packages docker-compose >/dev/null 2>&1 || true
  fi
  if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
    return 0
  fi
  if install_compose_binary && docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
    return 0
  fi
  die "Docker Compose v2 安装失败，请手动安装 docker-compose-plugin 后重试"
}

ensure_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    install_docker
  fi
  start_docker_daemon
  ensure_compose
}

write_host_env() {
  local tmp="${HOST_ENV}.tmp"
  {
    echo "# Solune host configuration (managed by install.sh)"
    echo "SOLUNE_MODE=${MODE}"
    if [ "$MODE" = "docker" ]; then
      echo "SOLUNE_IMAGE=${IMAGE}"
    else
      echo "SOLUNE_SOURCE=${SOURCE}"
      if [ -n "$VERSION" ]; then
        echo "SOLUNE_VERSION=${VERSION}"
      fi
      if [ -n "$INDEX_URL" ]; then
        echo "SOLUNE_INDEX_URL=${INDEX_URL}"
      fi
    fi
    echo "SOLUNE_PORT=${PORT}"
    echo "SOLUNE_DATA_DIR=${DATA_DIR}"
    echo "SOLUNE_MEDIA_DIR=${MEDIA_DIR}"
  } >"$tmp"
  mv "$tmp" "$HOST_ENV"
  chmod 600 "$HOST_ENV"
}

emit_env() {
  local key="$1" fallback="${2:-}"
  local value="${!key:-}"
  if [ -z "$value" ]; then
    value="$fallback"
  fi
  if [ -n "$value" ]; then
    printf '%s=%s\n' "$key" "$value"
  fi
}

write_app_env() {
  if [ -f "$APP_ENV" ] && [ "$RECONFIGURE" != "1" ]; then
    info "保留现有应用配置：$APP_ENV"
    return 0
  fi
  local tmp="${APP_ENV}.tmp"
  {
    if [ "$MODE" = "systemd" ]; then
      echo "# Solune application environment (edit then run: sudo systemctl restart solune)"
    else
      echo "# Solune application environment (edit then run: docker compose up -d)"
    fi
    printf 'SOLUNE_SITE_NAME=%s\n' "${SITE_NAME:-$DEFAULT_SITE_NAME}"
    emit_env SOLUNE_ALLOW_REGISTRATION "false"
    emit_env SOLUNE_HWACCEL "auto"
    emit_env SOLUNE_TRANSCODE_MAX_CONCURRENT "2"
    emit_env SOLUNE_CAST_ENABLED "true"
    emit_env SOLUNE_BASE_PATH ""
    local key
    while IFS= read -r key; do
      case "$key" in
        SOLUNE_INSTALL_DIR|SOLUNE_PORT|SOLUNE_DATA_DIR|SOLUNE_MEDIA_DIR|SOLUNE_VERSION|SOLUNE_IMAGE|SOLUNE_MODE|SOLUNE_SOURCE|SOLUNE_INDEX_URL|SOLUNE_DRY_RUN|SOLUNE_RECONFIGURE|SOLUNE_WAIT_SECONDS|SOLUNE_INSTALL_SCRIPT_URL|SOLUNE_ADMIN_USERNAME|SOLUNE_ADMIN_PASSWORD|SOLUNE_SITE_NAME|SOLUNE_ALLOW_REGISTRATION|SOLUNE_HWACCEL|SOLUNE_TRANSCODE_MAX_CONCURRENT|SOLUNE_CAST_ENABLED|SOLUNE_BASE_PATH)
          continue
          ;;
        SOLUNE_*)
          local value="${!key}"
          case "$value" in
            *$'\n'*|*$'\r'*)
              warn "跳过包含换行符的环境变量：$key"
              ;;
            *)
              printf '%s=%s\n' "$key" "$value"
              ;;
          esac
          ;;
      esac
    done < <(compgen -e | sort)
  } >"$tmp"
  mv "$tmp" "$APP_ENV"
  chmod 600 "$APP_ENV"
  info "已生成应用配置：$APP_ENV"
}

write_compose_file() {
  local tmp="${COMPOSE_FILE}.tmp"
  cat >"$tmp" <<'EOF'
# Managed by Solune install.sh. Put host-specific overrides (GPU devices, extra mounts, ...)
# in compose.override.yaml; the installer never touches that file.
services:
  solune:
    image: ${SOLUNE_IMAGE:-ghcr.io/thzxxart/solune:latest}
    container_name: solune
    restart: unless-stopped
    init: true
    security_opt:
      - no-new-privileges:true
    ports:
      - "${SOLUNE_PORT:-8000}:8000"
    volumes:
      - "${SOLUNE_DATA_DIR:-/opt/solune/data}:/data"
      - "${SOLUNE_MEDIA_DIR:-/opt/solune/media}:/media:ro"
    env_file:
      - app.env
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
EOF
  mv "$tmp" "$COMPOSE_FILE"
  chmod 644 "$COMPOSE_FILE"
}

prepare_directories() {
  mkdir -p "$INSTALL_DIR" "$DATA_DIR" "$MEDIA_DIR"
  if [ "$DRY_RUN" = "1" ]; then
    return 0
  fi
  if [ "$MODE" = "docker" ] && [ "$(id -u)" -eq 0 ]; then
    if ! chown -R "${CONTAINER_UID}:${CONTAINER_GID}" "$DATA_DIR" 2>/dev/null; then
      warn "无法将数据目录所有者设为 ${CONTAINER_UID}:${CONTAINER_GID}；若容器无法写入，请手动执行：chown -R ${CONTAINER_UID}:${CONTAINER_GID} ${DATA_DIR}"
    fi
  fi
}

ensure_tmp_dir() {
  if [ -z "$TMP_DIR" ] || [ ! -d "$TMP_DIR" ]; then
    TMP_DIR="$(mktemp -d)"
  fi
}

write_systemd_unit() {
  local target="$1" tmp="${1}.tmp"
  cat >"$tmp" <<EOF
[Unit]
Description=Solune (拾光) — self-hosted media center
Documentation=https://github.com/ThzxxArt/Solune
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${SERVICE_USER}
Group=${SERVICE_GROUP}
WorkingDirectory=${DATA_DIR}
EnvironmentFile=${APP_ENV}
Environment=HOME=${DATA_DIR}
Environment=PYTHONUNBUFFERED=1
Environment=SOLUNE_DATA_DIR=${DATA_DIR}
ExecStart=${VENV_DIR}/bin/solune serve --host 0.0.0.0 --port ${PORT} --data-dir ${DATA_DIR}
Restart=on-failure
RestartSec=5
TimeoutStopSec=30
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=${DATA_DIR}
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true

[Install]
WantedBy=multi-user.target
EOF
  mv "$tmp" "$target"
  chmod 644 "$target"
}

ensure_systemd() {
  if ! command -v systemctl >/dev/null 2>&1; then
    die "systemd 模式需要 systemctl（请安装 systemd 或改用默认 Docker 模式）"
  fi
  if [ ! -d /run/systemd/system ]; then
    die "systemd 模式需要 systemd 作为 init 系统（未检测到 /run/systemd/system）；容器环境请使用默认 Docker 模式"
  fi
}

ensure_ffmpeg() {
  if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    return 0
  fi
  info "未检测到 ffmpeg / ffprobe，正在自动安装…"
  install_packages ffmpeg || die "无法自动安装 ffmpeg，请先手动安装 ffmpeg / ffprobe 后重试"
  if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
    die "ffmpeg 安装失败：未找到 ffmpeg / ffprobe"
  fi
}

ensure_uv() {
  if command -v uv >/dev/null 2>&1; then
    UV_BIN="$(command -v uv)"
    return 0
  fi
  if [ -x /usr/local/bin/uv ]; then
    UV_BIN="/usr/local/bin/uv"
    return 0
  fi
  info "未检测到 uv，正在自动安装（用于提供 Python 3.13 运行时与虚拟环境）…"
  ensure_tmp_dir
  if ! curl -fsSL --connect-timeout 20 --max-time 120 https://astral.sh/uv/install.sh -o "$TMP_DIR/get-uv.sh"; then
    die "无法下载 uv 安装脚本（网络受限？）；可预先安装 uv 后重试"
  fi
  if ! env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh "$TMP_DIR/get-uv.sh"; then
    die "uv 自动安装失败，请手动安装 uv（https://docs.astral.sh/uv/）后重试"
  fi
  export PATH="/usr/local/bin:$PATH"
  if command -v uv >/dev/null 2>&1; then
    UV_BIN="$(command -v uv)"
  elif [ -x /usr/local/bin/uv ]; then
    UV_BIN="/usr/local/bin/uv"
  else
    die "uv 安装失败：未找到 uv 命令"
  fi
}

ensure_service_user() {
  if ! getent group "$SERVICE_GROUP" >/dev/null 2>&1; then
    groupadd --system "$SERVICE_GROUP" || die "无法创建系统组：${SERVICE_GROUP}"
  fi
  if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    local nologin
    nologin="$(command -v nologin || echo /usr/sbin/nologin)"
    useradd --system --gid "$SERVICE_GROUP" --home-dir "$DATA_DIR" --shell "$nologin" "$SERVICE_USER" ||
      die "无法创建系统用户：${SERVICE_USER}"
  fi
  if ! chown -R "${SERVICE_USER}:${SERVICE_GROUP}" "$DATA_DIR" 2>/dev/null; then
    die "无法将数据目录所有者设为 ${SERVICE_USER}:${SERVICE_GROUP}：$DATA_DIR"
  fi
}

prepare_systemd_venv() {
  mkdir -p "$PYTHON_DIR"
  chmod 755 "$INSTALL_DIR" "$PYTHON_DIR"
  info "正在准备 Python 3.13 运行时（uv 管理，目录：$PYTHON_DIR）…"
  if ! UV_PYTHON_INSTALL_DIR="$PYTHON_DIR" "$UV_BIN" python install --no-bin 3.13; then
    die "无法安装 Python 3.13 运行时（请检查网络后重试）"
  fi
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    info "正在创建虚拟环境：$VENV_DIR"
    if ! UV_PYTHON_INSTALL_DIR="$PYTHON_DIR" "$UV_BIN" venv --clear --python 3.13 --python-preference only-managed "$VENV_DIR"; then
      die "创建 Python 虚拟环境失败"
    fi
  fi
}

resolve_release_version() {
  if [ -n "$VERSION" ]; then
    return 0
  fi
  info "正在解析最新 GitHub Release 版本…"
  local effective tag
  if ! effective="$(curl -fsSL -o /dev/null -w '%{url_effective}' --connect-timeout 20 --max-time 60 https://github.com/ThzxxArt/Solune/releases/latest)"; then
    die "无法获取最新 GitHub Release（网络受限？）；请使用 --version 指定版本"
  fi
  tag="${effective##*/}"
  tag="${tag#v}"
  if [ -z "$tag" ]; then
    die "无法解析最新 Release 版本；请使用 --version 指定版本"
  fi
  validate_systemd_version "$tag"
  VERSION="$tag"
  info "最新 Release 版本：$VERSION"
}

download_release_wheel() {
  local wheel_name="solune-${VERSION}-py3-none-any.whl"
  local base_url="https://github.com/ThzxxArt/Solune/releases/download/v${VERSION}"
  local expected actual
  ensure_tmp_dir
  info "正在下载 GitHub Release wheel：${wheel_name}"
  if ! curl -fsSL --connect-timeout 20 --max-time 180 "${base_url}/${wheel_name}" -o "${TMP_DIR}/${wheel_name}"; then
    die "无法下载 Release wheel：${base_url}/${wheel_name}"
  fi
  if ! curl -fsSL --connect-timeout 20 --max-time 60 "${base_url}/SHA256SUMS.txt" -o "${TMP_DIR}/SHA256SUMS.txt"; then
    die "无法下载 Release 校验文件：${base_url}/SHA256SUMS.txt"
  fi
  expected="$(awk -v f="$wheel_name" '$2 == f { print $1; exit }' "${TMP_DIR}/SHA256SUMS.txt")"
  if [ -z "$expected" ]; then
    die "SHA256SUMS.txt 中未找到 ${wheel_name}"
  fi
  actual="$(sha256sum "${TMP_DIR}/${wheel_name}" | awk '{ print $1 }')"
  if [ "$actual" != "$expected" ]; then
    die "Release wheel 校验失败（期望 ${expected}，实际 ${actual}）"
  fi
  WHEEL_FILE="${TMP_DIR}/${wheel_name}"
}

prepare_systemd_package() {
  PACKAGE_ARGS=()
  if [ "$SOURCE" = "release" ]; then
    resolve_release_version
    download_release_wheel
    PACKAGE_ARGS=(--upgrade "$WHEEL_FILE")
  else
    if [ -n "$VERSION" ]; then
      PACKAGE_ARGS=(--upgrade "solune==${VERSION}")
    else
      PACKAGE_ARGS=(--upgrade solune)
    fi
  fi
  if [ -n "$INDEX_URL" ]; then
    PACKAGE_ARGS+=(--index-url "$INDEX_URL")
  fi
}

apply_systemd_package() {
  local was_active="$1"
  info "正在安装 Solune（来源：${SOURCE}${VERSION:+，版本 $VERSION}）…"
  if ! "$UV_BIN" pip install --python "$VENV_DIR/bin/python" "${PACKAGE_ARGS[@]}"; then
    if [ "$was_active" = "1" ]; then
      warn "Solune 安装失败，尝试恢复旧服务…"
      systemctl start "$SERVICE_NAME.service" >/dev/null 2>&1 || true
    fi
    die "Solune 安装失败（来源：${SOURCE}${VERSION:+，版本 $VERSION}）"
  fi
  if [ ! -x "$VENV_DIR/bin/solune" ]; then
    if [ "$was_active" = "1" ]; then
      warn "Solune 安装不完整，尝试恢复旧服务…"
      systemctl start "$SERVICE_NAME.service" >/dev/null 2>&1 || true
    fi
    die "Solune 安装失败：未找到 $VENV_DIR/bin/solune"
  fi
  chmod -R a+rX,go-w "$PYTHON_DIR" "$VENV_DIR" 2>/dev/null || true
  INSTALLED_VERSION="$("$VENV_DIR/bin/solune" version 2>/dev/null | awk '{print $2}')" || true
}

create_systemd_admin() {
  if [ -z "${SOLUNE_ADMIN_USERNAME:-}" ] && [ -z "${SOLUNE_ADMIN_PASSWORD:-}" ]; then
    return 0
  fi
  if [ -z "${SOLUNE_ADMIN_USERNAME:-}" ] || [ -z "${SOLUNE_ADMIN_PASSWORD:-}" ]; then
    warn "SOLUNE_ADMIN_USERNAME 与 SOLUNE_ADMIN_PASSWORD 需同时提供，已跳过自动创建管理员"
    return 0
  fi
  info "正在自动创建管理员账号：${SOLUNE_ADMIN_USERNAME}"
  if command -v systemd-run >/dev/null 2>&1 &&
    systemd-run --quiet --wait --pipe --collect --uid="$SERVICE_USER" --gid="$SERVICE_GROUP" \
      --property=WorkingDirectory="$DATA_DIR" --property=EnvironmentFile="$APP_ENV" \
      "$VENV_DIR/bin/solune" create-admin --username "$SOLUNE_ADMIN_USERNAME" \
      --password "$SOLUNE_ADMIN_PASSWORD" --data-dir "$DATA_DIR"; then
    ADMIN_CREATED=1
    return 0
  fi
  warn "systemd-run 不可用或执行失败，回退 runuser 创建管理员（不会加载 app.env 中的 SOLUNE_DB_URL 等配置）"
  if runuser -u "$SERVICE_USER" -- "$VENV_DIR/bin/solune" create-admin \
    --username "$SOLUNE_ADMIN_USERNAME" --password "$SOLUNE_ADMIN_PASSWORD" --data-dir "$DATA_DIR"; then
    ADMIN_CREATED=1
  else
    warn "自动创建管理员失败；可启动后在网页初始化，或手动执行 create-admin"
  fi
}

run_systemd_install() {
  ensure_systemd
  ensure_ffmpeg
  ensure_uv
  ensure_service_user
  prepare_systemd_venv
  prepare_systemd_package

  local was_active=0
  if systemctl is-active --quiet "${SERVICE_NAME}.service"; then
    was_active=1
    info "正在停止现有 Solune 服务以升级…"
    if ! systemctl stop "${SERVICE_NAME}.service"; then
      die "无法停止现有服务：${SERVICE_NAME}.service"
    fi
  fi

  apply_systemd_package "$was_active"
  create_systemd_admin

  write_systemd_unit "$SYSTEMD_UNIT_FILE"
  if ! systemctl daemon-reload; then
    die "systemctl daemon-reload 失败"
  fi
  if ! systemctl enable "${SERVICE_NAME}.service" >/dev/null 2>&1; then
    die "无法设置 ${SERVICE_NAME}.service 开机自启"
  fi
  info "正在启动 Solune systemd 服务…"
  if ! systemctl restart "${SERVICE_NAME}.service"; then
    die "Solune 服务启动失败；请检查：journalctl -u ${SERVICE_NAME}.service -n 100 --no-pager"
  fi

  info "等待 Solune 健康检查（最长 ${WAIT_SECONDS} 秒）…"
  if ! wait_for_health; then
    warn "健康检查未通过，最近服务日志："
    journalctl -u "${SERVICE_NAME}.service" -n 80 --no-pager 2>/dev/null || true
    die "Solune 未能在预期时间内就绪；请检查上方日志或执行：journalctl -u ${SERVICE_NAME}.service -f"
  fi
  print_summary
}

compose() {
  "${COMPOSE_CMD[@]}" --project-name solune --env-file "$HOST_ENV" \
    --project-directory "$INSTALL_DIR" -f "$COMPOSE_FILE" "$@"
}

wait_for_health() {
  local url="http://127.0.0.1:${PORT}/healthz"
  local deadline=$((SECONDS + WAIT_SECONDS))
  local body=""
  while [ "$SECONDS" -lt "$deadline" ]; do
    if body="$(curl -fsS --max-time 3 "$url" 2>/dev/null)"; then
      if printf '%s' "$body" | grep -q '"status"[[:space:]]*:[[:space:]]*"ok"'; then
        HEALTH_BODY="$body"
        return 0
      fi
    fi
    sleep 2
  done
  return 1
}

detect_lan_ip() {
  local ip=""
  ip="$(hostname -I 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/) {print $i; exit}}' || true)"
  if [ -z "$ip" ] && command -v ip >/dev/null 2>&1; then
    ip="$(ip route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "src") {print $(i+1); exit}}' || true)"
  fi
  if [ -z "$ip" ]; then
    ip="127.0.0.1"
  fi
  printf '%s' "$ip"
}

print_firewall_hint() {
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q 'Status: active'; then
    info "检测到 UFW 已启用；如局域网无法访问，请执行：ufw allow ${PORT}/tcp"
  elif command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
    info "检测到 firewalld 已启用；如局域网无法访问，请执行：firewall-cmd --permanent --add-port=${PORT}/tcp && firewall-cmd --reload"
  fi
}

print_summary() {
  local lan_ip base_path url_root admin_url version="" quoted_install_dir
  lan_ip="$(detect_lan_ip)"
  printf -v quoted_install_dir '%q' "$INSTALL_DIR"
  base_path="$(read_env_value "$APP_ENV" SOLUNE_BASE_PATH)"
  base_path="${base_path#/}"
  base_path="${base_path%/}"
  if [ -n "$base_path" ]; then
    url_root="http://${lan_ip}:${PORT}/${base_path}/"
    admin_url="http://${lan_ip}:${PORT}/${base_path}/admin/"
  else
    url_root="http://${lan_ip}:${PORT}/"
    admin_url="http://${lan_ip}:${PORT}/admin/"
  fi
  if [ -n "${HEALTH_BODY:-}" ]; then
    version="$(printf '%s' "$HEALTH_BODY" | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
  fi
  if [ -z "$version" ] && [ -n "${INSTALLED_VERSION:-}" ]; then
    version="$INSTALLED_VERSION"
  fi
  echo
  info "Solune 已安装并启动${version:+（版本 $version）}"
  info "用户侧：   $url_root"
  info "管理后台： $admin_url"
  info "健康检查： http://127.0.0.1:${PORT}/healthz"
  info "安装目录： $INSTALL_DIR"
  info "数据目录： $DATA_DIR"
  if [ "$MODE" = "systemd" ]; then
    info "运行方式： systemd 服务（${SERVICE_NAME}.service，用户 ${SERVICE_USER}）"
    info "媒体目录： $MEDIA_DIR（本机路径；管理后台媒体库填写该目录或其子目录）"
    info "应用配置： $APP_ENV（修改后执行：sudo systemctl restart ${SERVICE_NAME}）"
    info "服务管理： sudo systemctl status ${SERVICE_NAME}；日志：sudo journalctl -u ${SERVICE_NAME} -f"
    info "升级方式： 重新执行同一条安装命令即可（保留数据、媒体与配置）"
    info "卸载方式： curl -fsSL ${SCRIPT_URL} | sudo bash -s -- --mode systemd --dir ${quoted_install_dir} --uninstall"
  else
    info "媒体目录： $MEDIA_DIR（容器内路径 /media，只读挂载）"
    info "应用配置： $APP_ENV（修改后执行：cd ${quoted_install_dir} && sudo docker compose up -d）"
    info "升级方式： 重新执行同一条安装命令即可（保留数据、媒体与配置）"
    info "卸载方式： curl -fsSL ${SCRIPT_URL} | sudo bash -s -- --dir ${quoted_install_dir} --uninstall"
  fi
  if [ "${ADMIN_CREATED:-0}" = "1" ]; then
    info "管理员账号 ${SOLUNE_ADMIN_USERNAME} 已自动创建，可直接登录管理后台"
  else
    info "首次使用：打开上面的用户侧地址创建第一个管理员账号"
  fi
  print_firewall_hint
}

uninstall_solune() {
  if [ "$DRY_RUN" = "1" ]; then
    if [ "$MODE" = "systemd" ]; then
      info "dry-run：将停止并禁用 ${SERVICE_NAME}.service，并删除 $SYSTEMD_UNIT_FILE、$HOST_ENV、$APP_ENV、$VENV_DIR、$PYTHON_DIR"
      info "dry-run：将保留数据目录 $DATA_DIR 与媒体目录 $MEDIA_DIR"
    else
      info "dry-run：将停止并移除容器 solune，并删除 $COMPOSE_FILE、$HOST_ENV、$APP_ENV"
      info "dry-run：将保留数据目录 $DATA_DIR 与媒体目录 $MEDIA_DIR"
    fi
    return 0
  fi

  if [ "$MODE" = "systemd" ]; then
    info "正在停止并禁用 Solune systemd 服务…"
    if command -v systemctl >/dev/null 2>&1; then
      systemctl disable --now "${SERVICE_NAME}.service" >/dev/null 2>&1 || true
      systemctl stop "${SERVICE_NAME}.service" >/dev/null 2>&1 || true
    fi
    rm -f "$SYSTEMD_UNIT_FILE" "$UNIT_PREVIEW"
    if command -v systemctl >/dev/null 2>&1; then
      systemctl daemon-reload >/dev/null 2>&1 || true
    fi
    rm -rf "$VENV_DIR" "$PYTHON_DIR"
    rm -f "$HOST_ENV" "$APP_ENV"
    info "Solune systemd 服务与安装器运行时已移除"
    info "已保留数据目录：$DATA_DIR"
    info "已保留媒体目录：$MEDIA_DIR"
    info "系统用户 ${SERVICE_USER} 已保留；如需彻底清理，请在确认后手动删除数据 / 媒体目录与系统用户"
    return 0
  fi

  if command -v docker >/dev/null 2>&1; then
    info "正在停止并移除 Solune 容器…"
    if [ -f "$COMPOSE_FILE" ] && [ -f "$HOST_ENV" ]; then
      if docker compose version >/dev/null 2>&1; then
        docker compose --project-name solune --env-file "$HOST_ENV" \
          --project-directory "$INSTALL_DIR" -f "$COMPOSE_FILE" down --remove-orphans >/dev/null 2>&1 || true
      elif command -v docker-compose >/dev/null 2>&1; then
        docker-compose --project-name solune --env-file "$HOST_ENV" \
          --project-directory "$INSTALL_DIR" -f "$COMPOSE_FILE" down --remove-orphans >/dev/null 2>&1 || true
      fi
    fi
    docker rm -f solune >/dev/null 2>&1 || true
  fi
  rm -f "$COMPOSE_FILE" "$HOST_ENV" "$APP_ENV"
  info "Solune 容器与安装器配置已移除"
  info "已保留数据目录：$DATA_DIR"
  info "已保留媒体目录：$MEDIA_DIR"
  info "如需彻底删除数据，请在确认后手动删除上述目录"
}

run_docker_install() {
  ensure_docker

  info "正在拉取镜像：$IMAGE"
  if ! compose pull; then
    die "镜像拉取失败：$IMAGE。请检查网络或使用 --image 指定可访问的镜像源/自建镜像"
  fi

  if [ -n "${SOLUNE_ADMIN_USERNAME:-}" ] || [ -n "${SOLUNE_ADMIN_PASSWORD:-}" ]; then
    if [ -n "${SOLUNE_ADMIN_USERNAME:-}" ] && [ -n "${SOLUNE_ADMIN_PASSWORD:-}" ]; then
      info "正在自动创建管理员账号：${SOLUNE_ADMIN_USERNAME}"
      if ! compose run --rm --no-deps -T solune /app/.venv/bin/solune create-admin \
        --username "$SOLUNE_ADMIN_USERNAME" --password "$SOLUNE_ADMIN_PASSWORD" --data-dir /data; then
        warn "自动创建管理员失败；可启动后在网页初始化，或进入容器手动执行 create-admin"
      else
        ADMIN_CREATED=1
      fi
    else
      warn "SOLUNE_ADMIN_USERNAME 与 SOLUNE_ADMIN_PASSWORD 需同时提供，已跳过自动创建管理员"
    fi
  fi

  info "正在启动 Solune 容器…"
  if ! compose up -d --remove-orphans; then
    die "容器启动失败；请检查 Docker 状态、端口 ${PORT} 是否被占用，或是否存在同名 solune 容器（docker rm -f solune）"
  fi

  info "等待 Solune 健康检查（最长 ${WAIT_SECONDS} 秒）…"
  if ! wait_for_health; then
    warn "健康检查未通过，最近容器日志："
    compose logs --tail=80 solune || true
    die "Solune 未能在预期时间内就绪；请检查上方日志或执行：cd ${INSTALL_DIR} && sudo docker compose logs -f solune"
  fi
  print_summary
}

main() {
  parse_args "$@"
  resolve_install_paths
  require_root
  if [ "$UNINSTALL" = "1" ]; then
    uninstall_solune
    exit 0
  fi
  detect_os
  prepare_directories
  write_host_env
  write_app_env

  if [ "$MODE" = "docker" ]; then
    write_compose_file
  fi

  if [ "$DRY_RUN" = "1" ]; then
    if [ "$MODE" = "systemd" ]; then
      write_systemd_unit "$UNIT_PREVIEW"
      info "dry-run：已生成配置（未安装 ffmpeg / uv / Python / systemd 服务）"
      info "  $UNIT_PREVIEW（实际安装时写入 $SYSTEMD_UNIT_FILE）"
      info "  $HOST_ENV"
      info "  $APP_ENV"
      info "  模式：systemd，来源：$SOURCE${VERSION:+，版本 $VERSION}${INDEX_URL:+，索引：$INDEX_URL}，端口：$PORT，数据：$DATA_DIR，媒体：$MEDIA_DIR"
    else
      info "dry-run：已生成配置（未安装 Docker、未拉取镜像、未启动容器）"
      info "  $COMPOSE_FILE"
      info "  $HOST_ENV"
      info "  $APP_ENV"
      info "  镜像：$IMAGE，端口：$PORT，数据：$DATA_DIR，媒体：$MEDIA_DIR"
    fi
    exit 0
  fi

  ensure_base_tools
  if [ "$MODE" = "systemd" ]; then
    run_systemd_install
  else
    run_docker_install
  fi
}

main "$@"
