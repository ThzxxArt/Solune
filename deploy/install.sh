#!/usr/bin/env bash
# Solune (拾光) one-line online installer for Linux servers.
#
# Quick install:
#   curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
#
# The script installs Docker Engine + Compose if missing, creates a persistent deployment under
# /opt/solune (data/, media/, compose.yaml, .env, app.env), pulls the official GHCR image, starts
# the container and waits for /healthz. Re-running it upgrades the container while preserving
# data, media and application configuration.
set -Eeuo pipefail

SCRIPT_URL="${SOLUNE_INSTALL_SCRIPT_URL:-https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh}"
DEFAULT_INSTALL_DIR="/opt/solune"
DEFAULT_IMAGE_REPO="ghcr.io/thzxxart/solune"
DEFAULT_PORT="8000"
DEFAULT_SITE_NAME="拾光"
CONTAINER_UID="10001"
CONTAINER_GID="10001"

INSTALL_DIR=""
PORT=""
DATA_DIR=""
MEDIA_DIR=""
VERSION=""
IMAGE=""
SITE_NAME=""
DRY_RUN="${SOLUNE_DRY_RUN:-0}"
RECONFIGURE="${SOLUNE_RECONFIGURE:-0}"
UNINSTALL=0
WAIT_SECONDS="${SOLUNE_WAIT_SECONDS:-90}"
TMP_DIR=""
COMPOSE_CMD=()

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
  curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
  curl -fsSL .../install.sh | sudo bash -s -- [选项]

选项：
  --dir DIR          安装目录（默认 /opt/solune）
  --port PORT        Web 端口（默认 8000）
  --version TAG      镜像版本标签（默认 latest；也可指定具体发布版本标签）
  --image IMAGE      完整镜像地址（默认 ghcr.io/thzxxart/solune:<version>，可换镜像源）
  --data-dir DIR     数据目录（默认 <安装目录>/data）
  --media-dir DIR    媒体目录（默认 <安装目录>/media，以只读方式挂载到容器 /media）
  --site-name NAME   站点名称（默认 拾光）
  --reconfigure      重新生成 app.env（会覆盖手工修改；默认保留已有配置）
  --uninstall        停止并移除容器与安装器生成的配置（保留数据与媒体目录）
  --dry-run          只生成配置并显示将要执行的操作，不安装 Docker、不拉取镜像、不启动服务（非 root 需指定可写的 --dir）
  -h, --help         显示本帮助

常用环境变量：
  SOLUNE_PORT / SOLUNE_DATA_DIR / SOLUNE_MEDIA_DIR / SOLUNE_VERSION / SOLUNE_IMAGE
  SOLUNE_SITE_NAME / SOLUNE_BASE_PATH / SOLUNE_SECRET_KEY / SOLUNE_ALLOW_REGISTRATION
  SOLUNE_ADMIN_USERNAME + SOLUNE_ADMIN_PASSWORD（可选：启动前自动创建管理员）
  SOLUNE_RECONFIGURE=1 / SOLUNE_WAIT_SECONDS=90
  其余 SOLUNE_* 环境变量在首次安装时写入 <安装目录>/app.env 并传入容器。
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

  local existing_port existing_data existing_media
  existing_port="$(read_env_value "$HOST_ENV" SOLUNE_PORT)"
  existing_data="$(read_env_value "$HOST_ENV" SOLUNE_DATA_DIR)"
  existing_media="$(read_env_value "$HOST_ENV" SOLUNE_MEDIA_DIR)"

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
  if [ -z "$IMAGE" ]; then
    if [ -n "$VERSION" ]; then
      IMAGE="${DEFAULT_IMAGE_REPO}:${VERSION}"
    else
      IMAGE="${DEFAULT_IMAGE_REPO}:latest"
    fi
  fi
  if [ -z "$SITE_NAME" ]; then
    SITE_NAME="${SOLUNE_SITE_NAME:-}"
  fi

  validate_port "$PORT"
  validate_abs_dir "数据目录" "$DATA_DIR"
  validate_abs_dir "媒体目录" "$MEDIA_DIR"
  validate_image "$IMAGE"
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
  cat >"$tmp" <<EOF
# Solune host configuration (managed by install.sh)
SOLUNE_IMAGE=${IMAGE}
SOLUNE_PORT=${PORT}
SOLUNE_DATA_DIR=${DATA_DIR}
SOLUNE_MEDIA_DIR=${MEDIA_DIR}
EOF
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
    echo "# Solune application environment (edit then run: docker compose up -d)"
    printf 'SOLUNE_SITE_NAME=%s\n' "${SITE_NAME:-$DEFAULT_SITE_NAME}"
    emit_env SOLUNE_ALLOW_REGISTRATION "false"
    emit_env SOLUNE_HWACCEL "auto"
    emit_env SOLUNE_TRANSCODE_MAX_CONCURRENT "2"
    emit_env SOLUNE_CAST_ENABLED "true"
    emit_env SOLUNE_BASE_PATH ""
    local key
    while IFS= read -r key; do
      case "$key" in
        SOLUNE_INSTALL_DIR|SOLUNE_PORT|SOLUNE_DATA_DIR|SOLUNE_MEDIA_DIR|SOLUNE_VERSION|SOLUNE_IMAGE|SOLUNE_DRY_RUN|SOLUNE_RECONFIGURE|SOLUNE_WAIT_SECONDS|SOLUNE_INSTALL_SCRIPT_URL|SOLUNE_ADMIN_USERNAME|SOLUNE_ADMIN_PASSWORD|SOLUNE_SITE_NAME|SOLUNE_ALLOW_REGISTRATION|SOLUNE_HWACCEL|SOLUNE_TRANSCODE_MAX_CONCURRENT|SOLUNE_CAST_ENABLED|SOLUNE_BASE_PATH)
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
  if [ "$(id -u)" -eq 0 ]; then
    if ! chown -R "${CONTAINER_UID}:${CONTAINER_GID}" "$DATA_DIR" 2>/dev/null; then
      warn "无法将数据目录所有者设为 ${CONTAINER_UID}:${CONTAINER_GID}；若容器无法写入，请手动执行：chown -R ${CONTAINER_UID}:${CONTAINER_GID} ${DATA_DIR}"
    fi
  fi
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
  echo
  info "Solune 已安装并启动${version:+（版本 $version）}"
  info "用户侧：   $url_root"
  info "管理后台： $admin_url"
  info "健康检查： http://127.0.0.1:${PORT}/healthz"
  info "安装目录： $INSTALL_DIR"
  info "数据目录： $DATA_DIR"
  info "媒体目录： $MEDIA_DIR（容器内路径 /media，只读挂载）"
  info "应用配置： $APP_ENV（修改后执行：cd ${quoted_install_dir} && sudo docker compose up -d）"
  info "升级方式： 重新执行同一条安装命令即可（保留数据、媒体与配置）"
  info "卸载方式： curl -fsSL ${SCRIPT_URL} | sudo bash -s -- --dir ${quoted_install_dir} --uninstall"
  if [ "${ADMIN_CREATED:-0}" = "1" ]; then
    info "管理员账号 ${SOLUNE_ADMIN_USERNAME} 已自动创建，可直接登录管理后台"
  else
    info "首次使用：打开上面的用户侧地址创建第一个管理员账号"
  fi
  print_firewall_hint
}

uninstall_solune() {
  if [ "$DRY_RUN" = "1" ]; then
    info "dry-run：将停止并移除容器 solune，并删除 $COMPOSE_FILE、$HOST_ENV、$APP_ENV"
    info "dry-run：将保留数据目录 $DATA_DIR 与媒体目录 $MEDIA_DIR"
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
  write_compose_file

  if [ "$DRY_RUN" = "1" ]; then
    info "dry-run：已生成配置（未安装 Docker、未拉取镜像、未启动容器）"
    info "  $COMPOSE_FILE"
    info "  $HOST_ENV"
    info "  $APP_ENV"
    info "  镜像：$IMAGE，端口：$PORT，数据：$DATA_DIR，媒体：$MEDIA_DIR"
    exit 0
  fi

  ensure_base_tools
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

main "$@"
