## **1\. Authorization Context Loss (Confused Deputy)**

**Context:** An API Gateway forwards a request to the OrderService, which then calls the PaymentService.

### **Vulnerable (Node.js/Axios)**

The OrderService authenticates the user but uses its own generic service token to call the PaymentService, losing the user's specific context.

```
app.post('/orders', async (req, res) => {
    // User is authenticated here via req.user

    // Vulnerable: Dropping user context and using generic service credentials
    await axios.post('http://payment-service/charge', { amount: 100 }, {
        headers: { 'Authorization': `Bearer ${SERVICE_TOKEN}` }
    });

    res.send("Order placed");
});
```

###

### **Secure (Node.js/Axios)**

The OrderService forwards the original user's JWT (or issues a safely exchanged token) so the PaymentService can enforce per-user authorization logic.

```
app.post('/orders', async (req, res) => {
    // Secure: Forwarding the user's JWT so downstream services can authorize them
    const originalToken = req.headers.authorization;

    await axios.post('http://payment-service/charge', { amount: 100 }, {
        headers: { 'Authorization': originalToken }
    });

    res.send("Order placed");
});
```

##

## **2\. Server-Side Request Forgery (SSRF)**

**Context:** A microservice fetches an external image URL provided by the user to process it.

### **Vulnerable (Python/Requests)**

```
import requests
from flask import Flask, request

app = Flask(__name__)

@app.route('/fetch-image')
def fetch_image():
    image_url = request.args.get('url')
    # Vulnerable: The server fetches any URL blindly (e.g., http://169.254.169.254/ AWS Metadata)
    response = requests.get(image_url)
    return response.content
```

### **Secure (Python/Requests)**

```
import requests
from flask import Flask, request
from urllib.parse import urlparse

app = Flask(__name__)

ALLOWED_DOMAINS = ["images.example.com", "cdn.example.com"]

@app.route('/fetch-image')
def fetch_image():
    image_url = request.args.get('url')
    parsed_url = urlparse(image_url)

    # Secure: Validate the scheme and restrict to a strict allowlist of domains
    if parsed_url.scheme != "https" or parsed_url.hostname not in ALLOWED_DOMAINS:
        return "Invalid URL provided", 400

    response = requests.get(image_url, timeout=5)
    return response.content
```

##

## **3\. Unprotected Management & Actuator Endpoints**

**Context:** A Java Spring Boot microservice uses actuators for health monitoring.

### **Vulnerable (application.properties layout)**

The configuration widely exposes sensitive management endpoints (like /actuator/env or /actuator/heapdump) publicly without authentication.

```
# Vulnerable: Exposes all endpoints over the web
management.endpoints.web.exposure.include=*
# No Spring Security configured to block unauthenticated access
```

### **Secure (application.properties layout)**

```
# Secure: Expose only strictly necessary endpoints publicly
management.endpoints.web.exposure.include=health,info

# Use Spring Security or the API Gateway to secure the remaining endpoints:
spring.security.user.name=admin
spring.security.user.password=${ACTUATOR_SECURE_PASSWORD}
```

##

## **4\. Hardcoded Secrets in Distributed Configuration**

**Context:** A service attempting to connect to a shared distributed database.

### **Vulnerable (Node.js)**

```
// Vulnerable: Secrets hardcoded directly in the service repository/codebase
const dbConfig = {
    host: "postgres-cluster.internal",
    user: "service_user",
    password: "SuperSecretPassword123!"
};
db.connect(dbConfig);
```

### **Secure (Node.js)**

```
// Secure: Fetch secrets dynamically via environment variables injected at runtime
// by HashiCorp Vault, Kubernetes Secrets, or AWS Secrets Manager.
const dbConfig = {
    host: process.env.DB_HOST,
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD
};
db.connect(dbConfig);
```

##

## **5\. Insecure Data Deserialization**

**Context:** Microservices communicating by serializing complex objects via message queues (e.g., RabbitMQ, Kafka).

### **Vulnerable (Python/Pickle)**

```
import pickle
import pika

def callback(ch, method, properties, body):
    # Vulnerable: Using pickle allows arbitrary code execution via compromised payloads
    task_object = pickle.loads(body)
    process_task(task_object)

# Consuming messages from an internal queue
channel.basic_consume(queue='tasks', on_message_callback=callback, auto_ack=True)
channel.start_consuming()
```

### **Secure (Python/JSON)**

```
import json
import pika

def callback(ch, method, properties, body):
    # Secure: Use secure, data-only serialization formats like JSON or Protocol Buffers
    try:
        task_data = json.loads(body)
        process_task(task_data)
    except json.JSONDecodeError:
        print("Invalid message format")

channel.basic_consume(queue='tasks', on_message_callback=callback, auto_ack=True)
channel.start_consuming()
```

##

## **6\. Lack of Rate Limiting (Internal DoS)**

**Context:** An internal search microservice responding to upstream queries.

### **Vulnerable (Node.js/Express)**

```
// Vulnerable: The API processes an unlimited number of requests. If an upstream
// service misfires or loops, it can cause a cascading DoS failure.
app.get('/internal/search', async (req, res) => {
    let results = await elasticsearch.query(req.query.q);
    res.json(results);
});
```

### **Secure (Node.js/Express)**

```
const rateLimit = require("express-rate-limit");

// Secure: Even internal endpoints must have circuit breakers and quotas.
const internalLimiter = rateLimit({
  windowMs: 1 * 60 * 1000, // 1 minute
  max: 1000 // Limit each upstream service to 1000 requests per minute
});

app.get('/internal/search', internalLimiter, async (req, res) => {
    let results = await elasticsearch.query(req.query.q);
    res.json(results);
});
```

## **7\. Distributed Tracing Data Leakage**

**Context:** Services log extensive debug information to a centralized tracing platform like Jaeger or Datadog.

### **Vulnerable (Go)**

```
func HandlePayment(w http.ResponseWriter, r *http.Request) {
    span := tracer.StartSpan("HandlePayment")
    defer span.Finish()

    cardNumber := r.FormValue("card_number")

    // Vulnerable: Logging raw PII/PCI data directly to the tracing backend
    span.SetTag("customer.card", cardNumber)

    processPayment(cardNumber)
}
```

###

### **Secure (Go)**

```
func HandlePayment(w http.ResponseWriter, r *http.Request) {
    span := tracer.StartSpan("HandlePayment")
    defer span.Finish()

    cardNumber := r.FormValue("card_number")

    // Secure: Data masking/truncation applied before tagging and exporting
    maskedCard := "---" + cardNumber[len(cardNumber)-4:]
    span.SetTag("customer.card.last4", maskedCard)

    processPayment(cardNumber)
}
```

##

## **8\. Permissive CORS (Cross-Origin Resource Sharing)**

**Context:** The gateway or a backend service allowing the frontend Single Page Application (SPA) to communicate with it.

### **Vulnerable (Python/FastAPI)**

```
from fastapi.middleware.cors import CORSMiddleware

# Vulnerable: Allowing credentials over a wildcard origin permits attackers to hijack
# sessions if they trick an admin into visiting an evil domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### **Secure (Python/FastAPI)**

```
from fastapi.middleware.cors import CORSMiddleware

# Secure: Strict mapping of origins directly matching the deployed frontend application.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://dashboard.example.com", "https://api.example.com"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["*"],
)
```
