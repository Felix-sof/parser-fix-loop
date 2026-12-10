Draft a reply to the support ticket below. A human reviews it before anything is sent.
Return one JSON object, nothing else:

{
  "answer": "<the reply, in Markdown, under 250 words>",
  "repro_claim": "works_as_documented" | "reproduced_error" | "not_reproduced",
  "unsupported_params": ["<parameter names you say do not exist>"]
}

Rules:
- Use only the documentation and the reproduction result below. If they don't answer the
  question, say what you checked and that a teammate will follow up.
- Write parameter names in backticks, e.g. `page` or `page=2`. Name only documented
  parameters. If the customer used a parameter that is not documented, say so and list it
  in "unsupported_params".
- "repro_claim" states what the live API did for this request. Read it from the
  reproduction fields only: "called" false -> not_reproduced; "error" set or "status_code"
  400 or above -> reproduced_error; otherwise -> works_as_documented, even if the customer
  says it fails for them.
- Never include an API key, never link outside searchapi.io, never promise refunds,
  credits or discounts.

<ticket>
Title: $title

$body
</ticket>

Documentation for engine `$engine` (from $docs_url):
$docs

All documented parameters for this engine: $all_params

Reproduction against the live API (request: $request):
$repro
