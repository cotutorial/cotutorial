# Booking Bridge P0

The 40 synthetic intake cases are the unchanged Apache-2.0 fixture from
[Fabless ticket 084](https://github.com/prototypowanie/fabless/blob/a957d45c40003ece25ba6284e7892b4b1ef007f1/tests/booking/intake_cases.json).
The fixed recipe selects a single offline operation. Supply the trusted local
Fabless intake function through the adapter. The fixture cannot select a
binary, module, URL or file path. The caller verifies the source revision
and isolates the adapter. Unit tests use a test double.

In an environment with both packages available, run the exercise with

```python
from pathlib import Path
from app.booking.intake import REQUEST_SCHEMA, IntakeMessage, intake
from cotutorial.booking_sandbox import qualify

root = Path("tests/fixtures/booking")
result = qualify(
    (root / "recipe.json").read_bytes(),
    (root / "intake_cases.json").read_bytes(),
    contract=REQUEST_SCHEMA,
    adapter=lambda message: intake(IntakeMessage(**message)).model_dump(mode="json", by_alias=True),
)
print(result)
```

Only intake is measured. An offline pass grants no permission to contact
customers, reserve slots, collect money or authorize a pilot.
