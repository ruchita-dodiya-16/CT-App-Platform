# **Non-STRIDE Threat Modeling SOP**


## **1\. Purpose**

This SOP defines how an Application Security Engineer performs threat modeling without relying on STRIDE classification.

It focuses on:
\- Real-world thinking process
\- System understanding
\- Risk discovery based on usage and behavior

This will be used to:
\- Train AI models
\- Design threat assessment workflows
\- Replicate human security reasoning

## **2\. Key Principle**

\> Threat modeling is NOT about frameworks.
\> It is about understanding:
\> 👉 “How can this system be abused?”

## **3\. High-Level Workflow**

1\. Understand the system
2\. Identify assets
3\. Map user journeys
4\. Identify trust boundaries
5\. Think like an attacker
6\. Identify abuse cases
7\. Validate risks
8\. Suggest mitigations

##

## **4\. Step-by-Step SOP**

### **Step 1: Understand the System**

Goal:
Build a clear understanding of the application.

 Engineer Actions:
\- Review architecture diagrams
\- Identify:
  \- Frontend
  \- Backend
  \- APIs
  \- Databases
  \- External integrations
  \- AI components (LLMs, agents)

 AI Implementation:
\- Parse architecture or code
\- Extract components automatically

### **Step 2: Identify Critical Assets**

Goal:
Find what needs protection.

 Examples:
\- User data (PII)
\- Authentication tokens
\- Payment data
\- Internal APIs
\- AI prompts / responses

 AI Implementation:
\- Detect sensitive data patterns
\- Tag critical components

###

### **Step 3: Map User Journeys**

Goal:
Understand how users interact with the system.

 Example:
1\. User logs in
2\. Searches product
3\. Places order
4\. Makes payment

 Why Important:
👉 Most vulnerabilities exist in flows, not isolated code

 AI Implementation:
\- Infer flows from API endpoints
\- Build sequence of actions

### **Step 4: Identify Trust Boundaries**

Goal:
Find where trust changes.

Examples:
\- User → Backend
\- Backend → Database
\- App → Third-party API
\- User → AI model

 Risk:
👉 Every boundary \= attack opportunity

 AI Implementation:
\- Detect external calls
\- Identify input/output points

###

### **Step 5: Think Like an Attacker**

Goal:
Simulate attacker mindset.

Questions:
\- Can I bypass authentication?
\- Can I manipulate input?
\- Can I access other users’ data?
\- Can I trick the AI?

 AI Implementation:
\- Generate abuse scenarios
\- Simulate malicious inputs

### **Step 6: Identify Abuse Cases**

Goal:
Convert attacker thinking into concrete threats

Examples:
\- Login bypass
\- Data leakage via API
\- Prompt injection in AI
\- Unauthorized access to admin endpoints

AI Output Format:

\`\`\`json
{
  "abuse\_case": "User bypasses authentication using manipulated token",
  "entry\_point": "/api/login",
  "impact": "Account takeover",
  "likelihood": "High"
}
