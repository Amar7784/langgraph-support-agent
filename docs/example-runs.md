# Example terminal runs

Recorded with the default offline mock model (`LLM_PROVIDER=mock`). Dates are relative to the day you run it.

## A damaged item: the agent proposes a refund and waits for approval

```text
$ python -m app.cli --sample damaged --yes
LLM provider: mock

Ticket T-DCCB8B  from maya.chen@example.com
  Subject : Blender arrived broken (ORD-1042)

[triage]  category=refund  priority=high
  Refund request: Blender arrived broken (ORD-1042)
  plan:
    1. Look up the customer
    2. Find the order
    3. Check refund eligibility under the policy
    4. Read the refund policy

[agent]   tool calls
  1. lookup_customer({"email": "maya.chen@example.com"})
     -> {"email": "maya.chen@example.com", "name": "Maya Chen", "plan": "Plus", "customer_since...
  2. get_order({"order_id": "ORD-1042"})
     -> {"order_id": "ORD-1042", "email": "maya.chen@example.com", "item": "AeroBlend Pro blend...
  3. check_refund_eligibility({"order_id": "ORD-1042", "damaged": true})
     -> {"order_id": "ORD-1042", "eligible": true, "days_since_delivery": 4, "window_days": 60,...
  4. search_help_center({"query": "refund policy damaged return window"})
     -> [{"slug": "refund-policy", "title": "Refund policy", "content": "Items can be returned ...

[resolve] action=refund {'order_id': 'ORD-1042', 'amount': 89.0}
  rationale: Policy check passed: Delivered 4 days ago, inside the 60-day damaged-item window. Full refund of the order total.
  draft reply:
    | Hi Maya,
    | 
    | I'm sorry your AeroBlend Pro blender arrived damaged. I've refunded $89.00 for order ORD-1042 to your original payment method. It should show within 5 to 7 business days. You don't need to send it back.
    | 
    | Best,
    | Support team

[human_review] paused for approval:
  - Refunds move money.
  Approve? [y/n] y

[done]    status=resolved
  action result: {"refund_id": "RF-0001", "order_id": "ORD-1042", "amount": 89.0}
  reply sent to customer (simulated)
```

## A refund outside the return window: declined politely, no approval needed

```text
$ python -m app.cli --sample late-refund
LLM provider: mock

Ticket T-7502E6  from jonas.weber@example.com
  Subject : Refund for headphones ORD-0977

[triage]  category=refund  priority=high
  Refund request: Refund for headphones ORD-0977
  plan:
    1. Look up the customer
    2. Find the order
    3. Check refund eligibility under the policy
    4. Read the refund policy

[agent]   tool calls
  1. lookup_customer({"email": "jonas.weber@example.com"})
     -> {"email": "jonas.weber@example.com", "name": "Jonas Weber", "plan": "Plus", "customer_s...
  2. get_order({"order_id": "ORD-0977"})
     -> {"order_id": "ORD-0977", "email": "jonas.weber@example.com", "item": "Noise-cancelling ...
  3. check_refund_eligibility({"order_id": "ORD-0977", "damaged": false})
     -> {"order_id": "ORD-0977", "eligible": false, "days_since_delivery": 75, "window_days": 3...
  4. search_help_center({"query": "refund policy damaged return window"})
     -> [{"slug": "refund-policy", "title": "Refund policy", "content": "Items can be returned ...

[resolve] action=none {'order_id': 'ORD-0977'}
  rationale: Not refundable: Delivered 75 days ago, outside the 30-day return window. Warranty repair is still available.
  draft reply:
    | Hi Jonas,
    | 
    | Thanks for reaching out. Order ORD-0977 (Noise-cancelling headphones) was delivered on September 29, 2026, which is outside our 30-day return window, so I can't refund it. It's still covered by the 1-year warranty: if anything goes wrong with it, we'll repair it free, shipping included.
    | 
    | Best,
    | Support team

[done]    status=resolved
  reply sent to customer (simulated)
```

## An urgent billing dispute: escalation rejected by the reviewer

```text
$ python -m app.cli --sample double-charge --no
LLM provider: mock

Ticket T-47FA6A  from priya.nair@example.com
  Subject : Charged twice for our renewal

[triage]  category=billing  priority=urgent
  Billing request: Charged twice for our renewal
  plan:
    1. Look up the customer
    2. Find the order and its charges
    3. Read the billing policy

[agent]   tool calls
  1. lookup_customer({"email": "priya.nair@example.com"})
     -> {"email": "priya.nair@example.com", "name": "Priya Nair", "plan": "Business", "customer...
  2. list_orders({"email": "priya.nair@example.com"})
     -> [{"order_id": "ORD-1060", "email": "priya.nair@example.com", "item": "Business plan, an...
  3. search_help_center({"query": "charged twice duplicate charge dispute"})
     -> [{"slug": "billing-and-charges", "title": "Billing and duplicate charges", "content": "...

[resolve] action=escalate {'order_id': 'ORD-1060', 'team': 'billing'}
  rationale: Order shows 2 charges; billing policy says duplicate charges and dispute mentions go to the billing team the same day.
  draft reply:
    | Hi Priya,
    | 
    | I'm sorry about the duplicate charge for order ORD-1060 (Business plan, annual renewal). I've passed this to our billing team as a priority, and they'll reverse the extra charge within 2 business days. You don't need to contact your bank; we'll confirm by email once it's done.
    | 
    | Best,
    | Support team

[human_review] paused for approval:
  - Escalations hand the ticket to another team.
  - Ticket is urgent.
  Approve? [y/n] n

[done]    status=rejected
  nothing sent; handed to a human agent
```
