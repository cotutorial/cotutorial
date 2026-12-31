# P4 offline exercise

Use only the synthetic fixtures with local, verified checkouts. Run the
PersonAuth PHP PrivateBookingAccessTest and ConsultationCheckoutTest in
the payment project separately. Require successful exit codes and capture
their original stdout as bytes. The sample outputs in the unit tests are
test doubles. They cannot establish that the PHP suites ran.

With Fabless and CoTutorial on the local import path and this directory as
the working directory, use the fixed probe with the captured bytes.

```python
from exercise import probe
from cotutorial.private_booking_sandbox import qualify
aggregate = qualify(probe, access=access_stdout, payment=payment_stdout)
```

Ten authorization and handoff cases, one online clinic hold, four rejected
or redirected public inputs and five clinic status cases must match in
order. Keep observations private. Only the aggregate may leave the test
process. The SHA checks detect output changes. No run grants approval for a
pilot or demonstrates access to a real clinic or payment provider.
