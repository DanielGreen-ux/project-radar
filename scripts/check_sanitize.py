from app.services.reports import sanitize_body

CASES = [
    "<script>alert('xss')</script>Real report text here.",
    "<iframe src='evil'></iframe>Legit report.",
    "<b>Bold</b> and <i>italic</i> tags stripped.",
    "No tags, just plain text.",
    "Mixed <script>x</script> and <b>y</b> content.",
]

for c in CASES:
    print(f"IN:  {c!r}")
    print(f"OUT: {sanitize_body(c)!r}\n")