# Pricing, fees and compliance

Pricing reports compare the latest fresh advertised offer with the listing's recorded price policy in the same currency. The observation describes the recorded prices. Featured Offer loss requires a prior held offer and a fresh loss, stays active while loss is confirmed, and resolves when a fresh snapshot shows that the offer is held again. Revenue exposure estimates a day of sales from forecast velocity and recent observed net unit revenue.

Fee variance compares the actual charge with a positive expected charge in the listing account currency. Its default threshold is over 5%, and the incident becomes critical at 100 currency units of excess. The rule groups episodes by the source event identifier. A confirmed positive penalty comes from a penalty observation. Both charge exposures are one-time, and fee events do not change the daily finance series.

Reconcile an active fee or penalty incident with a reason and an opaque reference to the verification record. SkuPulse keeps the audit event and queues the same Jira issue for closure under the configured policy. A fee dispute draft requires recorded actual and expected charges and a verified order reference. The operator can copy it for review.

In demo mode, **Fee and offer** changes the FEE-001 fixture. The 1,000 USD anticipated charge becomes 1,120 USD, and the listing loses its Featured Offer. The normal sync creates two independent incidents. Run `make check-stage-8` for this scenario and earlier regressions.
