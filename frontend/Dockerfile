# Dev-only container (hot reload)
FROM node:20.19-slim

WORKDIR /app

COPY package*.json ./
RUN npm ci || npm install

COPY . .

# Tell Vite to listen on all interfaces
ENV HOST=0.0.0.0
ENV PORT=8080

EXPOSE 8080

# Run Vite dev server on 0.0.0.0:8080
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "8080"]
