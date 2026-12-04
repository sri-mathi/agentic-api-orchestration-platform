# PayPal Invoicing v2 Lifecycle Guide

## Overview
The PayPal Invoicing API (`/v2/invoicing/invoices`) lets merchants create, send, remind, track, cancel, and refund invoices.

## Invoice States and Lifecycle
1. **DRAFT**: An invoice is created with `POST /v2/invoicing/invoices` and has not yet been sent to the recipient. Draft invoices can be updated or deleted before sending.
2. **SENT**: Calling `POST /v2/invoicing/invoices/{invoice_id}/send` transitions the invoice to `SENT` and emails a payment link to the primary recipient.
3. **SCHEDULED**: When `send` is scheduled for a future date, the invoice remains `SCHEDULED` until the scheduled send timestamp.
4. **PARTIALLY_PAID**: If partial payments are enabled and the customer pays less than the total due, the invoice enters `PARTIALLY_PAID`.
5. **PAID**: Once the full invoice amount is captured, PayPal transitions the invoice to `PAID` and emits the `INVOICING.INVOICE.PAID` webhook event.
6. **MARKED_AS_PAID / CANCELLED / REFUNDED**: Merchants can record external payments (`MARKED_AS_PAID`), cancel unpaid invoices (`CANCELLED`), or record refunds (`REFUNDED`).

## Idempotency and Safety
Always include the `PayPal-Request-Id` header on `POST /v2/invoicing/invoices` so network retries do not create duplicate invoices. Invoice creation is treated as a high-risk write operation requiring explicit authorization and approval.

