## **1\. Race Condition (Time-of-Check to Time-of-Use)**

**Context:** Users apply a coupon code. If they send concurrent requests, the system might apply it multiple times before updating the "used" status in the database.

### **Vulnerable (Node.js/Express)**

```
app.post('/apply-coupon', async (req, res) => {
    const coupon = await db.Coupon.findOne({ id: req.body.couponId });

    // Time of check
    if (coupon && !coupon.isUsed) {
        await someAsyncCalculation();

        // Time of use (Vulnerable: Another request may have reached this point concurrently)
        await db.Coupon.update({ isUsed: true }, { where: { id: coupon.id } });
        res.send("Coupon applied!");
    } else {
        res.status(400).send("Coupon invalid or already used.");
    }
});
```

###

### **Secure (Node.js/Express)**

```
app.post('/apply-coupon', async (req, res) => {
    // Atomic update combines check and use into a single database operation
    const [updatedRows] = await db.Coupon.update(
        { is쫀used: true },
        { where: { id: req.body.couponId, isUsed: false } }
    );

    if (updatedRows > 0) {
        res.send("Coupon applied!");
    } else {
        res.status(400).send("Coupon invalid or already used.");
    }
});
```

##

## **2\. Inconsistent Workflow / Workflow Bypass**

**Context:** An e-commerce checkout flow requires completing payment before placing the order.

### **Vulnerable (Python/Flask)**

```
@app.route('/checkout/confirm_order', methods=['POST'])
def confirm_order():
    cart_id = session.get('cart_id')
    # Vulnerable: Assumes the user naturally came from the /checkout/payment step
    create_shipping_order(cart_id)
    return "Order Confirmed!"
```

### **Secure (Python/Flask)**

```
@app.route('/checkout/confirm_order', methods=['POST'])
def confirm_order():
    cart_id = session.get('cart_id')
    cart = get_cart(cart_id)

    # Secure: Explicitly verifies the required prerequisite state
    if cart.status != 'PAYMENT_COMPLETED':
        return "Error: Please complete payment first", 403

    create_shipping_order(cart_id)
    cart.status = 'ORDER_CONFIRMED'
    save_cart(cart)
    return "Order Confirmed!"
```

##

## **3\. Negative Quantity / Input Tampering**

**Context:** Buying items from a store. The user tampers with the quantity, supplying a negative number to reduce their total bill artificially.

### **Vulnerable (Node.js/Express)**

```
app.post('/add-to-cart', (req, res) => {
    const { productId, quantity } = req.body;
    const product = getProduct(productId);

    // Vulnerable: Fails to check if quantity is a positive integer
    const totalCost = product.price * quantity;
    cart.total += totalCost;

    res.send(`Added. Total is now ${cart.total}`);
});
```

### **Secure (Node.js/Express)**

```
app.post('/add-to-cart', (req, res) => {
    const { productId, quantity } = req.body;

    // Secure: Strict input validation on logical limits
    if (!Number.isInteger(quantity) || quantity <= 0 || quantity > 100) {
        return res.status(400).send("Invalid quantity");
    }

    const product = getProduct(productId);
    const totalCost = product.price * quantity;
    cart.total += totalCost;
    res.send(`Added. Total is now ${cart.total}`);
});
```

## **4\. Trusting Client Input for Server State (Price Tampering)**

**Context:** The client specifies the price of the item they are buying.

### **Vulnerable (Python/FastAPI)**

```
@app.post("/purchase")
def purchase_item(product_id: int, user_provided_price: float):
    # Vulnerable: The server trusts the client's assertion of the price
    charge_credit_card(user.id, user_provided_price)
    return {"status": "success"}
```

### **Secure (Python/FastAPI)**

```
@app.post("/purchase")
def purchase_item(product_id: int):
    # Secure: Server determines the price from a trusted server-side source
    product = db.query(Product).filter(Product.id == product_id).first()
    trusted_price = product.price

    charge_credit_card(user.id, trusted_price)
    return {"status": "success"}
```

## **5\. State Machine Violation**

**Context:** Canceling an order that has already been shipped or delivered.

### **Vulnerable (Python/FastAPI)**

```
@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    order = db.query(Order).filter(Order.id == order_id).first()

    # Vulnerable: Allows transition to Cancelled regardless of current state
    order.status = "CANCELLED"
    refund_user(order.user_id, order.total)
    db.commit()
    return {"msg": "Order cancelled"}
```

### **Secure (Python/FastAPI)**

```
@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    order = db.query(Order).filter(Order.id == order_id).first()

    # Secure: Validates that the current state permits this transition
    valid_pre_states = ["PENDING", "PROCESSING"]
    if order.status not in valid_pre_states:
        raise HTTPException(status_code=400, detail="Order cannot be cancelled in its current state")

    order.status = "CANCELLED"
    refund_user(order.user_id, order.total)
    db.commit()
    return {"msg": "Order cancelled"}
```

## **6\. Logic Flaw in Promotional Codes (Infinite Uses)**

**Context:** Applying a unique promo code to an order. The code is meant for one-time use per user.

### **Vulnerable (Node.js)**

```
app.post('/promo', async (req, res) => {
    // Vulnerable: Checks if promo is valid, but never records that THIS specific user used it
    const promo = await db.Promo.find({ code: req.body.code, isActive: true });

    if (promo) {
        req.session.discount = promo.amount;
        res.send("Promo applied");
    }
});
```

### **Secure (Node.js)**

```
app.post('/promo', async (req, res) => {
    const userId = req.user.id;
    const code = req.body.code;

    // Secure: Check for prior usage by this specific user
    const alreadyUsed = await db.UserPromos.find({ userId, code });
    if (alreadyUsed) return res.status(400).send("Promo already used");

    const promo = await db.Promo.find({ code, isActive: true });
    if (promo) {
        await db.UserPromos.create({ userId, code }); // Record the usage immediately
        req.session.discount = promo.amount;
        res.send("Promo applied");
    }
});
```

## **7\. Time-Based Logic Flaw (Expiration Bypass)**

**Context:** Password reset tokens expire after 1 hour, but the validation logic is flawed.

### **Vulnerable (Python)**

```
def verify_reset_token(token_string, current_client_time):
    token = db.get_token(token_string)

    # Vulnerable: Relies on user-controlled time input
    if token.expiration_date > current_client_time:
        return True
    return False
```

###

### **Secure (Python)**

```
import datetime

def verify_reset_token(token_string):
    token = db.get_token(token_string)

    # Secure: Relies strictly on authoritative, server-side UTC time
    server_time = datetime.datetime.now(datetime.timezone.utc)
    if token.expiration_date > server_time:
        return True
    return False
```

## **8\. Integer Overflow/Underflow in Financial Logic**

**Context:** Transferring funds between accounts.

### **Vulnerable (C++)**

```
void transferFunds(int fromAccount, int toAccount, int amount) {
    int balance = getBalance(fromAccount);

    // Vulnerable: If amount is large enough, balance - amount can wrap around.
    if (balance - amount >= 0) {
        deduct(fromAccount, amount);
        add(toAccount, amount);
    }
}
```

### **Secure (C++)**

```
void transferFunds(int fromAccount, int toAccount, unsigned int amount) {
    unsigned int balance = getBalance(fromAccount);

    // Secure: Direct comparison prevents integer subtraction wrap-around flaws.
    // Also enforce reasonable business limits.
    if (balance >= amount && amount > 0 && amount <= MAX_TRANSFER_LIMIT) {
        deduct(fromAccount, amount);
        add(toAccount, amount);
    }
}
```

##

## **9\. Privilege Escalation via Implicit Trust (Mass Assignment)**

**Context:** Updating user profile settings via a REST API.

### **Vulnerable (Node.js)**

```
app.put('/api/profile', (req, res) => {
    // Vulnerable: Mass assignment. Attacker can pass {"isAdmin": true} in the request body.
    db.User.update(req.body, { where: { id: req.user.id } });
    res.send("Profile updated");
});
```

### **Secure (Node.js)**

```
app.put('/api/profile', (req, res) => {
    // Secure: Whitelisted mass assignment. Only safe fields are explicitly extracted and saved.
    const safeData = {
        firstName: req.body.firstName,
        lastName: req.body.lastName,
        bio: req.body.bio
    };
    db.User.update(safeData, { where: { id: req.user.id } });
    res.send("Profile updated");
});
```

##

## **10\. Information Leakage via Inconsistent Logic (User Enumeration)**

**Context:** A password reset request endpoint that behaves differently depending on whether an email exists.

### **Vulnerable (Python/Flask)**

```
@app.route('/reset-password', methods=['POST'])
def reset():
    email = request.form['email']
    user = User.query.filter_by(email=email).first()

    # Vulnerable: Different responses allow attackers to enumerate valid email addresses in the system.
    if not user:
        return "Email not found in our system.", 404

    send_reset_email(user)
    return "Reset link sent!", 200
```

### **Secure (Python/Flask)**

```
@app.route('/reset-password', methods=['POST'])
def reset():
    email = request.form['email']
    user = User.query.filter_by(email=email).first()

    # Secure: Consistent response prevents enumeration. Log the attempt internally.
    if user:
        send_reset_email(user)

    return "If an account matches that email, a reset link has been sent.", 200
```
