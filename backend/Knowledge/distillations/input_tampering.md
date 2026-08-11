## Input integrity verification

**Purpose:** Verify that security-sensitive values are determined server-side from trusted sources, not accepted directly from client input. Attackers can modify any client-controlled value.

### Values requiring server-side determination

**Financial values:**
- Prices, unit costs, totals, subtotals
- Discounts, coupon values, promotional amounts
- Fees, taxes, shipping costs
- Currency codes, exchange rates

**Identity and authorization values:**
- User ID, account ID, session identifier
- Roles, permissions, privilege levels
- Tenant ID, organization ID, workspace ID
- Resource ownership indicators

**Business logic values:**
- Quantities, counts, limits
- Timestamps for security decisions (expiration, validity windows)
- Status values, state indicators
- Feature flags, entitlement indicators

**Cryptographic values:**
- Algorithm selections
- Key identifiers
- Nonce or IV values
- Signature parameters

### Verification requirements

**Trusted source of truth:**
- Security-sensitive values are retrieved from server-side data stores
- Values are looked up using authenticated caller's identity
- Client-supplied values for sensitive fields are ignored or validated against server state

**No client override:**
- Request parameters cannot override server-determined values
- Hidden form fields, headers, and cookies are not trusted for sensitive values
- Client-side calculations are re-validated server-side

**Numeric validation:**
- Numeric inputs are validated for correct type (integer vs float)
- Range validation enforces business-appropriate limits
- Sign validation prevents negative values where inappropriate
- Overflow and underflow conditions are handled

**Identifier binding:**
- Resource identifiers are validated against caller's authorization scope
- Identifiers cannot reference resources outside caller's access
- Batch operations validate each identifier individually

### Detection approach

1. **Map sensitive fields:** Identify all request fields that influence security decisions
2. **Trace field usage:** Follow each field from request to where it affects business logic
3. **Verify source:** Determine if server uses client value directly or retrieves from trusted source
4. **Check validation:** Verify validation rejects invalid values before they affect outcomes

### Flag criteria

Flag findings when client-controlled input is used for security-sensitive decisions without server-side validation, recalculation, or override from trusted sources.
