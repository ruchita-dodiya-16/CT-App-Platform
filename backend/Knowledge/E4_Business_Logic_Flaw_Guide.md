# **Business Logic Flaw Guide: Common Patterns and Mitigations**

Business logic flaws are application vulnerabilities that arise from a failure to anticipate unusual user behavior, circumventing the intended design in the application's underlying workflows. Standard automated scanners often miss these flaws because they require an understanding of what the application is *supposed* to do.

This guide documents four critical business logic flaw patterns:

1. Race Conditions
2. Workflow Bypass
3. Input Tampering
4. State Machine Violations

## **1\. Race Conditions (Time-of-Check to Time-of-Use)**

### **Definition**

A race condition occurs when two or more concurrent requests interact with the same shared resources, and the system fails to process them in a safe, synchronized sequential order. The most common type is the Time-of-Check to Time-of-Use (TOCTOU) flaw.

### **Common Scenario**

A user with a $50 gift card balance opens two browser tabs. They attempt to purchase a $40 item in both tabs simultaneously.

* **Tab 1 Check:** Balance is $50 (Valid).
* **Tab 2 Check:** Balance is $50 (Valid).
* **Tab 1 Use:** Deduct $40. Balance \= $10.
* **Tab 2 Use:** Deduct $40. Balance \= \-$30.

### **Vulnerable Pattern**

Checking a value, performing external operations, and then updating the value without locking the resource.

### **Mitigations**

* **Database Locks:** Use pessimistic locking (e.g., SELECT ... FOR UPDATE in SQL) when modifying shared resources.
* **Atomic Operations:** Rely on the database's atomic operations rather than pulling data into memory (e.g., UPDATE accounts SET balance \= balance \- 40 WHERE id \= 1 AND balance \>= 40).
* **Mutexes/Semaphores:** Implement distributed locks (via Redis or database) for multi-step transactional operations to ensure one request completes before another begins.

## **2\. Workflow Bypass**

### **Definition**

Workflow bypass occurs when an application expects a user to follow a specific sequence of steps (e.g., Cart \-\> Shipping \-\> Payment \-\> Receipt), but fails to enforce that the steps are completed in strict order on the backend.

### **Common Scenario**

An e-commerce site has a multi-step checkout. An attacker adds items to their cart, proceeds to the Payment step, but then manually modifies the URL to skip the Payment step and jump directly to the /order-confirmation API endpoint. If the backend doesn't verify payment status before finalizing the order, the attacker gets the items for free.

### **Vulnerable Pattern**

Relying solely on frontend routing to enforce step sequencing, or failing to maintain and verify a server-side "current step" state.

### **Mitigations**

* **Server-Side State Tracking:** Maintain a session variable (e.g., session.checkout\_step) on the server.
* **Strict Prerequisites:** At every step, verify that the required previous steps have been successfully completed (e.g., if not order.payment\_verified: return 403).
* **Deny by Default:** Endpoints handling late-stage workflows must default to rejecting the request unless explicitly proven valid.

##

## **3\. Input Tampering (Parameter Manipulation)**

### **Definition**

Input tampering is a business logic flaw where an attacker modifies application input (hidden fields, headers, cookies, API payloads) to manipulate the business logic, often to change prices, quantities, currency types, or product IDs.

### **Common Scenario**

An application calculates the total price of a cart on the frontend and submits it to the backend via a POST request: {"product\_id": 12, "quantity": 1, "price": 1000.00}. An attacker intercepts the request and changes "price": 1.00. The backend blindly processes the transaction for $1.00. Another variant is changing "quantity": \-1 to subtract from the total cost of other items.

### **Vulnerable Pattern**

Trusting the client to provide critical business data that the server already possesses or can calculate itself.

### **Mitigations**

* **Never Trust Client Input:** Always calculate critical values (like prices, shipping costs, discounts) on the server side using securely stored, trusted database records.
* **Aggressive Input Validation:** Ensure inputs like quantity strictly conform to allowed ranges (e.g., integers \> 0).
* **Integrity Checks:** If data *must* be passed via the client state, cryptographically sign it (e.g., using HMAC).

##

## **4\. State Machine Violations**

### **Definition**

Applications often act as state machines (e.g., an order moves from Pending \-\> Paid \-\> Shipped \-\> Delivered). A state machine violation occurs when an attacker forces the application into an invalid, undocumented, or illogical state transition.

### **Common Scenario**

An attacker has an order in the terminal Delivered state. They discover an API endpoint POST /api/orders/{id}/cancel that refunds the user's money and changes the state to Cancelled. If the endpoint doesn't check the *current* state of the order, the attacker can refund an order they have already physically received.

### **Vulnerable Pattern**

Failing to enforce valid state transitions. Allowing transitions from terminal states back to operational states, or allowing a user to jump states entirely.

### **Mitigations**

* **Strict State Transition Matrix:** Define exact valid transitions. For example, Pending can go to Paid or Cancelled. Delivered cannot go to Cancelled.
* **Centralized Logic:** Manage state transitions in a single, well-tested service layer rather than scattering the logic across multiple API controllers.
* **Pre-condition Checks:** Always load the entity from the database, verify its current state matches the required pre-requisite for the transition, and only then apply the change.
