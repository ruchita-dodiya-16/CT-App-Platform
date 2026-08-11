#!/bin/bash
# =============================================================================
# Quick diagnostic for website container accessibility
# Run this on the server to check why website (port 3000) isn't accessible
# =============================================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo "============================================"
echo "  Website Container Diagnostic"
echo "============================================"
echo ""

# 1. Check if website container exists and is running
echo "1. Website container status:"
if docker ps | grep -q website; then
    echo -e "   ${GREEN}✓ Container 'website' is running${NC}"
    docker ps --format "   {{.Names}}: {{.Status}} ({{.Ports}})" | grep website
else
    echo -e "   ${RED}✗ Container 'website' is NOT running${NC}"
    echo ""
    echo "   Check if it exists but stopped:"
    docker ps -a | grep website || echo "   No website container found at all"
    echo ""
    echo "   To start: cd /opt/cognitivtrust && docker compose up -d website"
    exit 1
fi

echo ""

# 2. Check if port 3000 is exposed
echo "2. Port 3000 binding:"
if docker port website 2>/dev/null | grep -q 3000; then
    echo -e "   ${GREEN}✓ Port 3000 is exposed${NC}"
    docker port website
else
    echo -e "   ${RED}✗ Port 3000 is NOT exposed${NC}"
    echo "   Check docker-compose.yml - website service should have:"
    echo "   ports:"
    echo "     - \"3000:3000\""
fi

echo ""

# 3. Check if something is listening on 3000
echo "3. Is anything listening on port 3000?"
if ss -tlnp | grep -q ":3000"; then
    echo -e "   ${GREEN}✓ Port 3000 is listening${NC}"
    ss -tlnp | grep ":3000"
else
    echo -e "   ${RED}✗ Nothing listening on port 3000${NC}"
fi

echo ""

# 4. Try to curl localhost:3000
echo "4. Can we reach localhost:3000?"
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 http://127.0.0.1:3000/ 2>/dev/null)
if [[ "$HTTP_CODE" == "200" ]] || [[ "$HTTP_CODE" == "304" ]]; then
    echo -e "   ${GREEN}✓ localhost:3000 returns HTTP $HTTP_CODE${NC}"
elif [[ "$HTTP_CODE" == "000" ]]; then
    echo -e "   ${RED}✗ Connection refused or timeout${NC}"
else
    echo -e "   ${YELLOW}? localhost:3000 returns HTTP $HTTP_CODE${NC}"
fi

echo ""

# 5. Check website container logs
echo "5. Recent website container logs:"
docker logs website --tail 10 2>&1 | head -15

echo ""

# 6. Check nginx config for website
echo "6. Nginx config for website domain:"
if grep -r "3000" /etc/nginx/sites-enabled/ 2>/dev/null | grep -q proxy_pass; then
    echo -e "   ${GREEN}✓ Found proxy_pass to port 3000${NC}"
    grep -r "server_name.*cognitivtrust" /etc/nginx/sites-enabled/ 2>/dev/null | grep -v "#"
else
    echo -e "   ${RED}✗ No proxy_pass to port 3000 found in nginx config${NC}"
    echo "   You need to add a server block for the website domain"
fi

echo ""

# 7. Test nginx can reach website
echo "7. Can nginx (as www-data) reach the website?"
sudo -u www-data curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 http://127.0.0.1:3000/ 2>/dev/null
HTTP_CODE=$?
if [[ "$HTTP_CODE" == "0" ]]; then
    echo -e "   ${GREEN}✓ www-data can reach localhost:3000${NC}"
else
    echo -e "   ${YELLOW}? Check if there are firewall rules blocking localhost${NC}"
fi

echo ""
echo "============================================"
echo "  Recommendations"
echo "============================================"

# Summary recommendations
if ! docker ps | grep -q website; then
    echo ""
    echo "1. Start the website container:"
    echo "   cd /opt/cognitivtrust && docker compose up -d website"
fi

if ! ss -tlnp | grep -q ":3000"; then
    echo ""
    echo "2. Rebuild the website container:"
    echo "   cd /opt/cognitivtrust && docker compose build website && docker compose up -d website"
fi

if ! grep -r "3000" /etc/nginx/sites-enabled/ 2>/dev/null | grep -q proxy_pass; then
    echo ""
    echo "3. Add nginx config for website:"
    echo "   Copy the website server block from deploy/nginx/sites-enabled/app.conf"
    echo "   to /etc/nginx/sites-enabled/app.conf"
    echo ""
    echo "   Then: sudo nginx -t && sudo systemctl reload nginx"
fi

echo ""
echo "Done."
