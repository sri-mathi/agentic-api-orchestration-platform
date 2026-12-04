# PayPal Disputes and Refunds Operations Guide

## Customer Disputes (`/v1/customer/disputes`)
A PayPal dispute occurs when a buyer challenges a transaction (for example `MERCHANDISE_OR_SERVICE_NOT_RECEIVED`, `UNAUTHORIZED_TRANSACTION`, or `DUPLICATE_TRANSACTION`).

### Dispute Lifecycle
1. **OPEN**: Initial state when a buyer opens an inquiry or claim.
2. **WAITING_FOR_SELLER_RESPONSE**: PayPal requests evidence or a response from the merchant before the response deadline.
3. **WAITING_FOR_BUYER_RESPONSE**: The merchant responded and PayPal awaits buyer confirmation.
4. **UNDER_REVIEW**: PayPal dispute specialists review submitted evidence and transaction logs.
5. **RESOLVED**: Final outcome is reached (merchant wins, buyer refunded, or closed).

## Refunds (`/v2/payments/captures/{capture_id}/refund`)
Merchants can issue full or partial refunds against a captured payment.
- Refunds are high-risk financial write operations and require explicit human approval and `payment:refund` permission.
- Refund amounts must be positive and cannot exceed the remaining captured payment balance.
- Webhook events `CUSTOMER.DISPUTE.CREATED` and `PAYMENT.CAPTURE.REFUNDED` synchronize dispute and refund status into PostgreSQL.

