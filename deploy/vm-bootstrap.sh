#!/usr/bin/env bash
# ============================================================================
# CognitivTrust Platform - VM Bootstrap Script
# ============================================================================
# Production-ready automated setup for Ubuntu 22.04+ and Debian 11+
#
# Purpose: One-command deployment from fresh VM to production-ready system
#
# Supported OS:
# - Ubuntu 22.04 LTS (Jammy Jellyfish)
# - Ubuntu 24.04 LTS (Noble Numbat)
# - Debian 11 (Bullseye)
# - Debian 12 (Bookworm)
#
# VM only needs: Docker + ports 80/443 open
# Everything else (nginx, SSL, certbot) runs inside the proxy container.
#
# Features:
# - Interactive domain/IP configuration
# - Docker-based proxy handles SSL (Let's Encrypt or self-signed)
# - Idempotent (safe to re-run)
# - Comprehensive error handling
# ============================================================================

set -euo pipefail

# ============================================================================
# CONFIGURATION & GLOBALS
# ============================================================================

SCRIPT_VERSION="4.0.0"
LOG_FILE="/var/log/ct-setup-$(date +%Y%m%d-%H%M%S).log"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
INSTALL_DIR="/opt/cognitivtrust"

# Config persistence
CONFIG_DIR="/etc/cognitivtrust"
CONFIG_FILE="$CONFIG_DIR/bootstrap.conf"

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Service configuration (will be populated interactively)
declare -A SERVICE_DOMAINS
# Core services always deployed; brain-api and mkdocs are optional (brain/dev compose).
SERVICE_NAMES=("website" "frontend" "backend" "mcp-gateway" "brain-api" "mkdocs")

# Public IP (auto-detected)
PUBLIC_IP=""

# SSL email for Let's Encrypt
SSL_EMAIL=""

# ============================================================================
# CONFIG PERSISTENCE - Save/Load choices between runs
# ============================================================================

save_config() {
    mkdir -p "$CONFIG_DIR"
    cat > "$CONFIG_FILE" <<EOF
# CognitivTrust Bootstrap Configuration
# Generated: $(date)
# Re-run the script to update domains

SSL_EMAIL="$SSL_EMAIL"

# Custom service domains (empty = nip.io auto-subdomains when PUBLIC_IP is real,
# or self-signed path routing when loopback/local).
DOMAIN_website="${SERVICE_DOMAINS[website]:-}"
DOMAIN_frontend="${SERVICE_DOMAINS[frontend]:-}"
DOMAIN_backend="${SERVICE_DOMAINS[backend]:-}"
DOMAIN_mcp_gateway="${SERVICE_DOMAINS[mcp-gateway]:-}"
DOMAIN_brain="${SERVICE_DOMAINS[brain-api]:-}"
DOMAIN_docs="${SERVICE_DOMAINS[mkdocs]:-}"
EOF
    chmod 600 "$CONFIG_FILE"
    success "Configuration saved to $CONFIG_FILE"
}

load_config() {
    if [[ -f "$CONFIG_FILE" ]]; then
        info "Found existing configuration at $CONFIG_FILE"
        source "$CONFIG_FILE"

        SERVICE_DOMAINS[website]="${DOMAIN_website:-}"
        SERVICE_DOMAINS[frontend]="${DOMAIN_frontend:-}"
        SERVICE_DOMAINS[backend]="${DOMAIN_backend:-}"
        SERVICE_DOMAINS[mcp-gateway]="${DOMAIN_mcp_gateway:-}"
        SERVICE_DOMAINS[brain-api]="${DOMAIN_brain:-}"
        SERVICE_DOMAINS[mkdocs]="${DOMAIN_docs:-}"

        return 0
    fi
    return 1
}

show_saved_config() {
    echo ""
    echo "  Current saved configuration:"
    echo ""

    local has_domains=false
    for d in "${SERVICE_DOMAINS[@]}"; do [[ -n "$d" ]] && has_domains=true && break; done

    if [[ "$has_domains" == "true" ]]; then
        echo "  Mode: DOMAIN (virtual hosts + Let's Encrypt)"
        for service in "${SERVICE_NAMES[@]}"; do
            local domain="${SERVICE_DOMAINS[$service]:-}"
            if [[ -n "$domain" ]]; then
                echo "    • $service: https://$domain"
            else
                echo "    • $service: (no domain)"
            fi
        done
        [[ -n "${SSL_EMAIL:-}" ]] && echo -e "\n  SSL Email: $SSL_EMAIL"
    elif is_public_ip; then
        echo "  Mode: nip.io auto-subdomains (Let's Encrypt)"
        echo "    • website:     https://$(nip_io_website)/"
        echo "    • platform:    https://$(nip_io_platform)/"
        echo "    • api:         https://$(nip_io_api)/"
        echo "    • mcp-gateway: https://$(nip_io_mcp)/"
        echo "    • brain-api:   https://$(nip_io_brain)/  (optional)"
        echo "    • mkdocs:      https://$(nip_io_docs)/   (optional)"
        echo "    • raw IP:      https://$PUBLIC_IP/  →  redirected to website"
        [[ -n "${SSL_EMAIL:-}" ]] && echo -e "\n  SSL Email: $SSL_EMAIL"
    else
        echo "  Mode: LOOPBACK / LOCAL (self-signed TLS, path-based routing)"
        echo "    • platform:    https://localhost/app/"
        echo "    • api:         https://localhost/api/"
        echo "    • mcp-gateway: https://localhost/mcp/"
    fi
    echo ""
}

# ============================================================================
# LOGGING & OUTPUT FUNCTIONS
# ============================================================================

log() {
    local level="$1"
    shift
    local message="$*"
    local timestamp
    timestamp="$(date '+%Y-%m-%d %H:%M:%S')"
    echo -e "${timestamp} [${level}] ${message}" | tee -a "$LOG_FILE"
}

info()    { log "INFO"    "${BLUE}ℹ${NC}  $*"; }
success() { log "SUCCESS" "${GREEN}✓${NC}  $*"; }
warning() { log "WARNING" "${YELLOW}⚠${NC}  $*"; }
error()   { log "ERROR"   "${RED}✗${NC}  $*"; }

fatal() {
    error "$*"
    error "Setup failed. Check logs at: $LOG_FILE"
    exit 1
}

section() {
    echo ""
    echo "============================================================================"
    echo "  $*"
    echo "============================================================================"
    echo ""
}

# ============================================================================
# PREREQUISITE CHECKS
# ============================================================================

check_root() {
    if [[ $EUID -ne 0 ]]; then
        fatal "This script must be run as root or with sudo"
    fi
}

check_os() {
    if [[ ! -f /etc/os-release ]]; then
        fatal "Cannot detect OS. This script requires Ubuntu 22.04+ or Debian 11+"
    fi

    source /etc/os-release

    if [[ "$ID" != "ubuntu" && "$ID" != "debian" ]]; then
        fatal "This script is designed for Ubuntu or Debian. Detected: $ID"
    fi

    if [[ "$ID" == "ubuntu" ]]; then
        local version_major="${VERSION_ID%%.*}"
        if [[ "$version_major" -lt 22 ]]; then
            fatal "Ubuntu 22.04 or newer required. Found: $VERSION_ID"
        fi
        success "OS Check: Ubuntu $VERSION_ID"
    elif [[ "$ID" == "debian" ]]; then
        local version_major="${VERSION_ID%%.*}"
        if [[ "$version_major" -lt 11 ]]; then
            fatal "Debian 11 (Bullseye) or newer required. Found: $VERSION_ID ($VERSION_CODENAME)"
        fi
        success "OS Check: Debian $VERSION_ID ($VERSION_CODENAME)"
    fi
}

detect_public_ip() {
    info "Detecting public IP address..."

    PUBLIC_IP=$(curl -s -4 https://ifconfig.me 2>/dev/null || \
                curl -s -4 https://api.ipify.org 2>/dev/null || \
                curl -s -4 https://icanhazip.com 2>/dev/null || \
                echo "")

    if [[ -z "$PUBLIC_IP" ]]; then
        warning "Could not auto-detect public IP"
        PUBLIC_IP=""
    else
        success "Detected public IP: $PUBLIC_IP"
    fi
}

# Returns 0 (true) when PUBLIC_IP is a real routable address, 1 otherwise.
is_public_ip() {
    [[ -n "$PUBLIC_IP" ]] && \
    [[ ! "$PUBLIC_IP" =~ ^127\. ]] && \
    [[ "$PUBLIC_IP" != "::1" ]]
}

# Compute nip.io subdomains for the current PUBLIC_IP.
# These match exactly what the proxy auto-populates in docker-entrypoint.sh.
nip_io_website()  { echo "www-${PUBLIC_IP}.nip.io"; }
nip_io_platform() { echo "app-${PUBLIC_IP}.nip.io"; }
nip_io_api()      { echo "api-${PUBLIC_IP}.nip.io"; }
nip_io_mcp()      { echo "mcp-${PUBLIC_IP}.nip.io"; }
nip_io_brain()    { echo "brain-${PUBLIC_IP}.nip.io"; }
nip_io_docs()     { echo "docs-${PUBLIC_IP}.nip.io"; }

check_disk_space() {
    local required_gb=20
    local available_gb
    available_gb=$(df -BG / | awk 'NR==2 {print $4}' | sed 's/G//')

    if [[ "$available_gb" -lt "$required_gb" ]]; then
        warning "Low disk space: ${available_gb}GB available (${required_gb}GB recommended)"
    else
        success "Disk space: ${available_gb}GB available"
    fi
}

# ============================================================================
# INTERACTIVE CONFIGURATION
# ============================================================================

interactive_setup() {
    section "COGNITIVTRUST PLATFORM - INTERACTIVE SETUP"

    if load_config; then
        echo ""
        echo "═══════════════════════════════════════════════════════════════"
        echo "  EXISTING CONFIGURATION FOUND"
        echo "═══════════════════════════════════════════════════════════════"
        show_saved_config
        echo "Options:"
        echo "  [1] Use saved config (recommended for re-runs)"
        echo "  [2] Reconfigure everything"
        echo "  [3] Add/update domains only"
        echo ""
        read -p "Enter choice [1]: " config_choice
        config_choice=${config_choice:-1}

        case "$config_choice" in
            1) info "Using saved configuration" ;;
            3) _prompt_domain_updates ;;
            *) _do_full_interactive_setup ;;
        esac
    else
        _do_full_interactive_setup
    fi

    # Show final summary
    echo ""
    echo "═══════════════════════════════════════════════════════════════"
    echo "  CONFIGURATION SUMMARY"
    echo "═══════════════════════════════════════════════════════════════"
    echo ""
    show_saved_config
    echo "═══════════════════════════════════════════════════════════════"
    echo ""
    read -p "Proceed? [Y/n]: " confirm
    [[ ! "${confirm:-Y}" =~ ^[Yy]$ ]] && { info "Cancelled"; exit 0; }

    save_config
}

_prompt_domain_updates() {
    echo ""
    echo "Update domains (Enter to keep current, or type new domain):"
    for service in "${SERVICE_NAMES[@]}"; do
        local current="${SERVICE_DOMAINS[$service]:-}"
        local prompt="  $service"
        [[ -n "$current" ]] && prompt="$prompt [$current]" || prompt="$prompt [IP mode]"
        read -p "$prompt: " new_domain
        if [[ -n "$new_domain" ]]; then
            SERVICE_DOMAINS[$service]="$new_domain"
            info "Updated: $service → https://$new_domain"
        fi
    done

    local has_domains=false
    for d in "${SERVICE_DOMAINS[@]}"; do [[ -n "$d" ]] && has_domains=true && break; done
    if [[ "$has_domains" == "true" && -z "${SSL_EMAIL:-}" ]]; then
        read -p "Email for Let's Encrypt: " SSL_EMAIL
    fi
}

_do_full_interactive_setup() {
    echo ""
    echo "═══════════════════════════════════════════════════════════════"
    echo "  Domain Configuration"
    echo "═══════════════════════════════════════════════════════════════"
    echo ""
    echo "  Public IP: ${PUBLIC_IP:-<undetected>}"
    echo ""
    if is_public_ip; then
        echo "  Leave all domains blank to use nip.io auto-subdomains:"
        echo "    www / app / api / mcp / brain / docs — <prefix>-${PUBLIC_IP}.nip.io"
        echo "  The proxy obtains Let's Encrypt certs for all subdomains automatically."
        echo "  Raw IP access is redirected to the website subdomain."
        echo ""
        echo "  Set custom domains below only if you own a DNS name for this server."
        echo "  brain-api and mkdocs are optional (require brain/dev compose)."
    else
        echo "  No public IP detected — self-signed TLS will be used (localhost only)."
        echo "  Custom domains require a publicly reachable server."
    fi
    echo ""

    for service in "${SERVICE_NAMES[@]}"; do
        read -p "  $service domain (blank = auto): " domain
        if [[ -n "$domain" ]]; then
            SERVICE_DOMAINS[$service]="$domain"
            info "  $service → https://$domain"
        else
            SERVICE_DOMAINS[$service]=""
            if is_public_ip; then
                info "  $service → nip.io auto-subdomain"
            else
                info "  $service → localhost (self-signed)"
            fi
        fi
    done

    echo ""
    local has_domains=false
    for d in "${SERVICE_DOMAINS[@]}"; do [[ -n "$d" ]] && has_domains=true && break; done

    if [[ "$has_domains" == "true" ]] || is_public_ip; then
        echo "  An email address is required for Let's Encrypt certificate issuance."
        read -p "Email for Let's Encrypt: " SSL_EMAIL
        [[ -z "$SSL_EMAIL" ]] && warning "No SSL email set — Let's Encrypt certs will not be issued"
    else
        SSL_EMAIL=""
        info "Loopback/local mode: self-signed TLS only, no Let's Encrypt"
    fi
}

# ============================================================================
# PACKAGE INSTALLATION
# ============================================================================

update_system() {
    section "UPDATING SYSTEM PACKAGES"

    info "Running apt update..."
    apt-get update -qq || fatal "Failed to update package lists"

    info "Upgrading existing packages..."
    DEBIAN_FRONTEND=noninteractive apt-get upgrade -yq || warning "Some packages failed to upgrade"

    success "System packages updated"
}

install_base_packages() {
    section "INSTALLING BASE PACKAGES"

    local packages=(
        "curl"
        "wget"
        "git"
        "ca-certificates"
        "gnupg"
        "lsb-release"
        "ufw"
        "fail2ban"
        "htop"
        "jq"
        "openssl"
    )

    info "Installing base packages: ${packages[*]}"

    DEBIAN_FRONTEND=noninteractive apt-get install -yq "${packages[@]}" || fatal "Failed to install base packages"

    success "Base packages installed"
}

install_docker() {
    section "INSTALLING DOCKER & DOCKER COMPOSE"

    if command -v docker &>/dev/null; then
        local existing_version
        existing_version=$(docker --version | awk '{print $3}' | sed 's/,$//')
        success "Docker already installed: $existing_version"
    else
        info "Installing Docker..."

        source /etc/os-release
        local docker_os="$ID"

        info "Detected OS: $docker_os ($VERSION_CODENAME)"

        rm -f /etc/apt/sources.list.d/docker.list
        rm -f /etc/apt/keyrings/docker.asc
        rm -f /etc/apt/keyrings/docker.gpg

        install -m 0755 -d /etc/apt/keyrings
        curl -fsSL "https://download.docker.com/linux/${docker_os}/gpg" -o /etc/apt/keyrings/docker.asc || fatal "Failed to download Docker GPG key"
        chmod a+r /etc/apt/keyrings/docker.asc

        echo \
          "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${docker_os} ${VERSION_CODENAME} stable" | \
          tee /etc/apt/sources.list.d/docker.list > /dev/null

        apt-get update || fatal "Failed to update apt cache after adding Docker repo."

        DEBIAN_FRONTEND=noninteractive apt-get install -yq \
            docker-ce \
            docker-ce-cli \
            containerd.io \
            docker-buildx-plugin \
            docker-compose-plugin || fatal "Failed to install Docker"

        success "Docker installed: $(docker --version)"
    fi

    systemctl enable docker
    systemctl start docker

    success "Docker service is active"
}

disable_host_nginx() {
    section "DISABLING HOST NGINX (proxy container handles this)"

    if command -v nginx &>/dev/null; then
        if systemctl is-active --quiet nginx 2>/dev/null; then
            info "Stopping host nginx to avoid port conflicts..."
            systemctl stop nginx 2>/dev/null || true
        fi
        systemctl disable nginx 2>/dev/null || true
        success "Host nginx stopped and disabled"
    else
        success "No host nginx found (good — proxy container will handle it)"
    fi
}

# ============================================================================
# FIREWALL CONFIGURATION
# ============================================================================

configure_firewall() {
    section "CONFIGURING FIREWALL (UFW)"

    info "Setting default policies..."
    ufw default deny incoming
    ufw default allow outgoing

    info "Allowing SSH (port 22)..."
    ufw allow 22/tcp

    info "Allowing HTTP (port 80) for proxy..."
    ufw allow 80/tcp

    info "Allowing HTTPS (port 443) for proxy..."
    ufw allow 443/tcp

    info "Enabling firewall..."
    echo "y" | ufw enable

    success "Firewall configured (only SSH + 80/443 open)"
}

# ============================================================================
# APPLICATION DEPLOYMENT
# ============================================================================

setup_install_directory() {
    section "SETTING UP INSTALLATION DIRECTORY"

    if [[ -d "$PROJECT_ROOT/.git" ]]; then
        info "Detected: Running from existing repository at $PROJECT_ROOT"

        if [[ "$PROJECT_ROOT" == "$INSTALL_DIR" ]]; then
            success "Already at $INSTALL_DIR"
        else
            echo ""
            echo "You are running from: $PROJECT_ROOT"
            echo "Default install location: $INSTALL_DIR"
            echo ""
            echo "Options:"
            echo "  [1] Use current directory ($PROJECT_ROOT) - recommended"
            echo "  [2] Copy to $INSTALL_DIR"
            echo ""
            read -p "Choose [1]: " install_choice
            install_choice=${install_choice:-1}

            if [[ "$install_choice" == "2" ]]; then
                if [[ -d "$INSTALL_DIR" ]]; then
                    info "Updating existing installation..."
                    rsync -av --exclude='.git' --exclude='node_modules' --exclude='.venv' \
                          --exclude='volumes' --exclude='.env' \
                          "$PROJECT_ROOT/" "$INSTALL_DIR/" || fatal "Failed to sync repository"
                else
                    mkdir -p "$INSTALL_DIR"
                    cp -r "$PROJECT_ROOT"/* "$INSTALL_DIR/" || fatal "Failed to copy repository"
                    cp -r "$PROJECT_ROOT"/.env.example "$INSTALL_DIR/" 2>/dev/null || true
                    cp -r "$PROJECT_ROOT"/.gitignore "$INSTALL_DIR/" 2>/dev/null || true
                fi
                success "Repository copied to $INSTALL_DIR"
            else
                INSTALL_DIR="$PROJECT_ROOT"
                success "Using current directory: $INSTALL_DIR"
            fi
        fi
    elif [[ -d "$INSTALL_DIR/.git" ]]; then
        info "Repository already exists at $INSTALL_DIR"
        cd "$INSTALL_DIR"
        git fetch origin || warning "Failed to fetch updates"
        git pull origin main || git pull origin master || warning "Failed to pull updates"
        success "Repository updated"
    else
        echo ""
        echo "No repository found. Enter the Git repository URL:"
        read -p "Repository URL: " repo_url
        [[ -z "$repo_url" ]] && fatal "Repository URL is required"
        mkdir -p "$INSTALL_DIR"
        git clone "$repo_url" "$INSTALL_DIR" || fatal "Failed to clone repository"
        success "Repository cloned to $INSTALL_DIR"
    fi

    cd "$INSTALL_DIR" || fatal "Failed to change to $INSTALL_DIR"
    info "Working directory: $(pwd)"
}

setup_environment_file() {
    section "CONFIGURING ENVIRONMENT VARIABLES"

    cd "$INSTALL_DIR"

    if [[ -f .env ]]; then
        info ".env file already exists — preserving existing values"
        cp .env ".env.backup.$(date +%Y%m%d-%H%M%S)"
    else
        if [[ -f .env.example ]]; then
            info "No .env found — seeding from .env.example..."
            cp .env.example .env
        else
            warning ".env.example not found — creating minimal .env"
            touch .env
        fi
    fi

    # Only generate secrets if they are missing or still set to placeholder values
    _maybe_generate_secret "SESSION_SECRET"  "your_session_secret_change_in_production"
    _maybe_generate_secret "JWT_SECRET"      "your_jwt_secret_change_in_production"
    # ENCRYPTION_KEY must be Fernet URL-safe base64 — openssl rand produces standard base64
    # (contains '+' and '/') which Fernet rejects. Use Python to generate it correctly.
    _maybe_generate_fernet_key "ENCRYPTION_KEY" "your_encryption_key"

    # Determine service URLs based on domain/IP configuration
    local has_domains=false
    for d in "${SERVICE_DOMAINS[@]}"; do [[ -n "$d" ]] && has_domains=true && break; done

    local website_url frontend_url backend_url

    if [[ "$has_domains" == "true" ]]; then
        # Explicit custom domains — fall back to nip.io if a particular service is unset
        website_url="https://${SERVICE_DOMAINS[website]:-$(nip_io_website)}"
        frontend_url="https://${SERVICE_DOMAINS[frontend]:-$(nip_io_platform)}"
        backend_url="https://${SERVICE_DOMAINS[backend]:-$(nip_io_api)}"
        upsert_env "VITE_APP_BASE_PATH" "/"
    elif is_public_ip; then
        # nip.io auto-subdomains — proxy handles cert issuance, we just set the URLs
        website_url="https://$(nip_io_website)"
        frontend_url="https://$(nip_io_platform)"
        backend_url="https://$(nip_io_api)"
        upsert_env "VITE_APP_BASE_PATH" "/"
    else
        # Loopback / local only — self-signed, path-based routing
        website_url="https://localhost"
        frontend_url="https://localhost/app"
        backend_url="https://localhost/api"
        upsert_env "VITE_APP_BASE_PATH" "/app/"
    fi

    upsert_env "WEBSITE_URL"       "$website_url"
    upsert_env "FRONTEND_URL"      "$frontend_url"
    upsert_env "API_BASE"          "$backend_url"
    upsert_env "VITE_API_BASE_URL" "$backend_url"

    # Ensure placeholder keys exist (won't overwrite existing values)
    _ensure_env_key "SLACK_LEADS_WEBHOOK_URL"
    _ensure_env_key "SMTP_HOST"
    _ensure_env_key "SMTP_PORT"         "587"
    _ensure_env_key "SMTP_USER"
    _ensure_env_key "SMTP_PASS"
    _ensure_env_key "SMTP_FROM"
    _ensure_env_key "SMTP_TLS"          "true"
    _ensure_env_key "LEADS_NOTIFICATION_EMAIL"

    success "Environment file configured (existing values preserved)"

    echo ""
    warning "IMPORTANT: Please review and update .env with:"
    echo "  • ANTHROPIC_API_KEY"
    echo "  • OAuth credentials (GOOGLE_CLIENT_ID, GH_CLIENT_ID, etc.)"
    echo "  • SLACK_LEADS_WEBHOOK_URL or SMTP_HOST + LEADS_NOTIFICATION_EMAIL"
    echo "  • Optional: LOGFIRE_TOKEN, SENTRY_DSN, POSTHOG_API_KEY"
    echo ""
    echo "Edit: nano $INSTALL_DIR/.env"
    echo ""
    read -p "Press Enter to continue after reviewing .env (or Ctrl+C to exit)..."
}

# Helper to upsert a key in .env (always overwrites)
upsert_env() {
    local key="$1"
    local value="$2"
    if grep -q "^${key}=" .env 2>/dev/null; then
        sed -i "s|^${key}=.*|${key}=${value}|" .env
    else
        echo "${key}=${value}" >> .env
    fi
}

# Generate and set a secret only if missing or still a known placeholder
_maybe_generate_secret() {
    local key="$1"
    shift
    local placeholders=("$@")
    local current=""

    if grep -q "^${key}=" .env 2>/dev/null; then
        current=$(grep "^${key}=" .env | head -1 | cut -d= -f2-)
    fi

    if [[ -z "$current" ]]; then
        upsert_env "$key" "$(openssl rand -base64 32)"
        return
    fi

    for ph in "${placeholders[@]}"; do
        if [[ "$current" == "$ph" ]]; then
            upsert_env "$key" "$(openssl rand -base64 32)"
            return
        fi
    done
}

# Like _maybe_generate_secret but generates a Fernet-compatible URL-safe base64 key.
# Fernet rejects standard base64 (contains '+' and '/'); it requires URL-safe base64
# ('-' and '_'). Uses Python which is always present in the backend image environment.
_maybe_generate_fernet_key() {
    local key="$1"
    shift
    local placeholders=("$@")
    local current=""

    if grep -q "^${key}=" .env 2>/dev/null; then
        current=$(grep "^${key}=" .env | head -1 | cut -d= -f2-)
    fi

    _gen_fernet() {
        python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" 2>/dev/null \
            || python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
    }

    if [[ -z "$current" ]]; then
        upsert_env "$key" "$(_gen_fernet)"
        return
    fi

    for ph in "${placeholders[@]}"; do
        if [[ "$current" == "$ph" ]]; then
            upsert_env "$key" "$(_gen_fernet)"
            return
        fi
    done
}

# Add a key to .env only if it doesn't already exist
_ensure_env_key() {
    local key="$1"
    local default_value="${2:-}"
    if ! grep -q "^${key}=" .env 2>/dev/null; then
        echo "${key}=${default_value}" >> .env
    fi
}

deploy_with_docker() {
    section "DEPLOYING WITH DOCKER COMPOSE"

    cd "$INSTALL_DIR"

    info "Creating volume directories..."
    mkdir -p volumes/{redis,rabbitmq,postgres,celerybeat}
    mkdir -p volumes/backend/organization_workspace
    mkdir -p volumes/proxy/{certs,letsencrypt,certbot-webroot,logs}

    info "Writing proxy environment variables to .env..."
    upsert_env "DOMAIN_WEBSITE"  "${SERVICE_DOMAINS[website]:-}"
    upsert_env "DOMAIN_PLATFORM" "${SERVICE_DOMAINS[frontend]:-}"
    upsert_env "DOMAIN_API"      "${SERVICE_DOMAINS[backend]:-}"
    upsert_env "DOMAIN_MCP"      "${SERVICE_DOMAINS[mcp-gateway]:-}"
    upsert_env "DOMAIN_BRAIN"    "${SERVICE_DOMAINS[brain-api]:-}"
    upsert_env "DOMAIN_DOCS"     "${SERVICE_DOMAINS[mkdocs]:-}"
    upsert_env "SSL_EMAIL"       "${SSL_EMAIL:-}"
    upsert_env "PUBLIC_IP"       "${PUBLIC_IP:-}"

    success "Proxy env vars written to .env"

    info "Building Docker images..."
    docker compose build || fatal "Failed to build Docker images"

    info "Starting services..."
    docker compose up -d || fatal "Failed to start services"

    info "Waiting for services to become healthy..."
    local max_wait=180
    local elapsed=0

    while [[ $elapsed -lt $max_wait ]]; do
        local healthy_count
        healthy_count=$(docker compose ps --format json 2>/dev/null | grep -c '"healthy"' || echo "0")
        if [[ "$healthy_count" -ge 3 ]]; then
            break
        fi
        sleep 5
        elapsed=$((elapsed + 5))
        echo -n "."
    done
    echo ""

    docker compose ps

    success "Docker deployment complete (including proxy on :80/:443)"
}

# ============================================================================
# HEALTH CHECKS & VERIFICATION
# ============================================================================

verify_deployment() {
    section "VERIFYING DEPLOYMENT"

    info "Checking Docker services..."
    docker compose ps

    info "Testing proxy health..."
    local attempts=0
    local proxy_ok=false
    while [[ $attempts -lt 5 ]]; do
        if curl -sf --max-time 5 http://localhost/nginx-health > /dev/null 2>&1; then
            proxy_ok=true
            break
        fi
        sleep 3
        attempts=$((attempts + 1))
    done

    if [[ "$proxy_ok" == "true" ]]; then
        success "Proxy is healthy (http://localhost/nginx-health)"
    else
        warning "Proxy health check failed (may still be starting)"
    fi

    info "Testing service routes via proxy..."
    for route in "/" "/app/" "/api/health"; do
        local code
        code=$(curl -sk -o /dev/null -w "%{http_code}" --max-time 5 "https://localhost${route}" 2>/dev/null || echo "000")
        if [[ "$code" =~ ^(200|301|302)$ ]]; then
            success "https://localhost${route} => HTTP $code"
        else
            warning "https://localhost${route} => HTTP $code (may still be starting)"
        fi
    done

    if ufw status | grep -q "Status: active"; then
        success "Firewall is active"
    else
        warning "Firewall is not active"
    fi

    success "Deployment verification complete"
}

# ============================================================================
# POST-INSTALLATION TASKS
# ============================================================================

print_access_info() {
    section "INSTALLATION COMPLETE!"

    echo ""
    echo "═══════════════════════════════════════════════════════════════════════"
    echo "  COGNITIVTRUST - DEPLOYMENT READY"
    echo "═══════════════════════════════════════════════════════════════════════"
    echo ""
    echo "  Service Endpoints:"
    echo ""

    local has_domains=false
    for d in "${SERVICE_DOMAINS[@]}"; do [[ -n "$d" ]] && has_domains=true && break; done

    if [[ "$has_domains" == "true" ]]; then
        echo "  Mode: DOMAIN (virtual hosts + Let's Encrypt)"
        echo ""
        [[ -n "${SERVICE_DOMAINS[website]:-}" ]]     && echo "  [+] Marketing Website: https://${SERVICE_DOMAINS[website]}"
        [[ -n "${SERVICE_DOMAINS[frontend]:-}" ]]    && echo "  [+] Platform App:      https://${SERVICE_DOMAINS[frontend]}"
        [[ -n "${SERVICE_DOMAINS[backend]:-}" ]]     && echo "  [+] Backend API:       https://${SERVICE_DOMAINS[backend]}"
        [[ -n "${SERVICE_DOMAINS[mcp-gateway]:-}" ]] && echo "  [+] MCP Gateway:       https://${SERVICE_DOMAINS[mcp-gateway]}"
    elif is_public_ip; then
        echo "  Mode: nip.io auto-subdomains (Let's Encrypt)"
        echo ""
        echo "  [+] Marketing Website: https://$(nip_io_website)/"
        echo "  [+] Platform App:      https://$(nip_io_platform)/"
        echo "  [+] Backend API:       https://$(nip_io_api)/"
        echo "  [+] MCP Gateway:       https://$(nip_io_mcp)/"
        echo "  [+] Brain API:         https://$(nip_io_brain)/  (if brain compose active)"
        echo "  [+] Internal Docs:     https://$(nip_io_docs)/   (if dev compose active)"
        echo ""
        echo "  Raw IP access (http(s)://$PUBLIC_IP) is redirected to the website."
        echo ""
        echo "  Note: Let's Encrypt certs are obtained on first proxy startup."
        echo "  Check progress: docker compose logs -f proxy"
    else
        echo "  Mode: LOCAL / LOOPBACK (self-signed TLS, path-based routing)"
        echo ""
        echo "  [+] Platform App:  https://localhost/app/"
        echo "  [+] Backend API:   https://localhost/api/"
        echo "  [+] MCP Gateway:   https://localhost/mcp/"
        echo ""
        echo "  Note: Self-signed certificate — browsers will show a warning."
        echo "  This mode is for local development only."
    fi

    echo ""
    echo "═══════════════════════════════════════════════════════════════════════"
    echo ""
    echo "  Next Steps:"
    echo ""
    echo "  1. Set missing secrets in .env:"
    echo "     nano $INSTALL_DIR/.env"
    echo ""
    echo "  2. Monitor services:"
    echo "     docker compose logs -f          # all services"
    echo "     docker compose logs -f proxy    # proxy / SSL logs"
    echo "     docker compose logs -f backend  # API logs"
    echo ""
    echo "  3. Force SSL renewal:"
    echo "     docker compose exec proxy certbot renew --force-renewal"
    echo "     docker compose exec proxy nginx -s reload"
    echo ""
    echo "  4. View proxy nginx config:"
    echo "     docker compose exec proxy cat /etc/nginx/conf.d/default.conf"
    echo ""
    echo "  5. Review this log:"
    echo "     cat $LOG_FILE"
    echo ""
    echo "═══════════════════════════════════════════════════════════════════════"
    echo ""
}

create_maintenance_scripts() {
    section "CREATING MAINTENANCE SCRIPTS"

    local scripts_dir="$INSTALL_DIR/scripts"
    mkdir -p "$scripts_dir"

    cat > "$scripts_dir/backup.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR="/backups/ct-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
cp -r /opt/cognitivtrust/.env "$BACKUP_DIR/"
docker compose -f /opt/cognitivtrust/docker-compose.yml exec -T postgres pg_dump -U ct_user cognitivtrust > "$BACKUP_DIR/database.sql"
echo "Backup saved to: $BACKUP_DIR"
EOF

    cat > "$scripts_dir/update.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
cd /opt/cognitivtrust
echo "==> Pulling latest code..."
git pull
echo "==> Building Docker images..."
docker compose build
echo "==> Rolling restart..."
docker compose up -d
echo "==> Update complete!"
docker compose ps
EOF

    chmod +x "$scripts_dir"/*.sh

    success "Maintenance scripts created in $scripts_dir"
}

# ============================================================================
# MAIN EXECUTION
# ============================================================================

main() {
    echo ""
    echo "═══════════════════════════════════════════════════════════════════════"
    echo "  CognitivTrust Platform - VM Bootstrap Script v${SCRIPT_VERSION}"
    echo "═══════════════════════════════════════════════════════════════════════"
    echo ""
    echo "  VM requirements: Docker + ports 80/443"
    echo "  Everything else runs inside containers."
    echo ""

    info "Logging to: $LOG_FILE"

    # Pre-flight checks
    check_root
    check_os
    detect_public_ip
    check_disk_space

    # Interactive configuration
    interactive_setup

    # System updates & Docker
    update_system
    install_base_packages
    install_docker

    # Disable host nginx if present (proxy container owns :80/:443)
    disable_host_nginx

    # Security
    configure_firewall

    # Application deployment
    setup_install_directory
    setup_environment_file
    deploy_with_docker

    # Verification
    verify_deployment

    # Maintenance
    create_maintenance_scripts

    # Final output
    print_access_info

    success "Setup completed successfully!"
}

main "$@"
