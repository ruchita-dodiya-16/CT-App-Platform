#!/bin/bash
# =============================================================================
# Nginx Connectivity Diagnostic Script
# =============================================================================
# Run this on your server to diagnose why nginx can't reach containers
# =============================================================================

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo "=========================================="
echo "  Nginx Connectivity Diagnostics"
echo "=========================================="
echo ""

# Check if nginx is running
echo -n "1. Nginx process: "
if pgrep -x nginx > /dev/null; then
    echo -e "${GREEN}Running${NC}"
else
    echo -e "${RED}NOT RUNNING${NC}"
    echo "   Start with: sudo systemctl start nginx"
fi

# Check nginx config
echo -n "2. Nginx config test: "
if sudo nginx -t 2>&1 | grep -q "successful"; then
    echo -e "${GREEN}Valid${NC}"
else
    echo -e "${RED}Invalid${NC}"
    sudo nginx -t 2>&1
fi

# Check Docker services
echo ""
echo "3. Docker container status:"
docker ps --format "   {{.Names}}: {{.Status}}" | grep -E "(website|frontend|backend|mcp)"

# Check port bindings
echo ""
echo "4. Port bindings (services accessible from host):"
echo "   Checking localhost connectivity..."

for port in 3000 8080 8000 7001; do
    echo -n "   localhost:$port - "
    if curl -s -o /dev/null -w "%{http_code}" --connect-timeout 2 http://127.0.0.1:$port/health 2>/dev/null | grep -qE "200|404|405"; then
        echo -e "${GREEN}Reachable${NC}"
    elif curl -s -o /dev/null -w "%{http_code}" --connect-timeout 2 http://127.0.0.1:$port/ 2>/dev/null | grep -qE "200|301|302"; then
        echo -e "${GREEN}Reachable${NC}"
    else
        echo -e "${RED}Not reachable${NC}"
    fi
done

# Check if nginx can resolve Docker names
echo ""
echo "5. Can nginx resolve Docker container names?"
echo "   (This only works if nginx is IN Docker on same network)"

if docker network ls | grep -q appnet; then
    echo "   Docker network 'appnet' exists"

    # Check if nginx is in Docker
    if docker ps | grep -q nginx; then
        echo "   Nginx is running as a Docker container"
        nginx_container=$(docker ps --format "{{.Names}}" | grep nginx | head -1)
        echo "   Container: $nginx_container"

        # Test DNS resolution from nginx container
        echo ""
        echo "   Testing DNS resolution from nginx container:"
        for service in website frontend backend mcp-gateway; do
            echo -n "   $service: "
            if docker exec "$nginx_container" nslookup "$service" 2>/dev/null | grep -q "Address"; then
                echo -e "${GREEN}Resolves${NC}"
            else
                echo -e "${RED}Cannot resolve${NC}"
            fi
        done
    else
        echo -e "   ${YELLOW}Nginx is NOT in Docker${NC}"
        echo "   → Nginx cannot use Docker DNS (container names like 'website')"
        echo "   → Must use localhost:PORT (127.0.0.1:3000, etc.)"
        echo ""
        echo "   ${YELLOW}SOLUTION:${NC}"
        echo "   Use deploy/nginx/docker-host.conf instead of multi-domain.conf"
        echo "   This config uses 127.0.0.1:PORT instead of container names"
    fi
else
    echo -e "   ${RED}Docker network 'appnet' not found${NC}"
fi

# Show nginx error log
echo ""
echo "6. Recent nginx errors:"
sudo tail -5 /var/log/nginx/error.log 2>/dev/null || echo "   No error log found"

echo ""
echo "=========================================="
echo "  Recommendations"
echo "=========================================="

# Check current nginx config
if grep -q "proxy_pass http://website:" /etc/nginx/sites-enabled/* 2>/dev/null; then
    echo ""
    echo -e "${YELLOW}Your nginx config uses Docker container names (website, frontend, etc.)${NC}"
    echo "But nginx is running on the host, not in Docker."
    echo ""
    echo "FIX: Update nginx config to use localhost:PORT"
    echo ""
    echo "Replace:"
    echo "  proxy_pass http://website:3000"
    echo "With:"
    echo "  proxy_pass http://127.0.0.1:3000"
    echo ""
    echo "Or use the docker-host.conf file:"
    echo "  sudo cp deploy/nginx/docker-host.conf /etc/nginx/sites-available/cognitivtrust"
    echo "  sudo nginx -t && sudo systemctl reload nginx"
fi

echo ""
echo "Done."
