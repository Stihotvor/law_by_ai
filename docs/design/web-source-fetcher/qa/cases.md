# QA cases: web source fetcher

### QA-001 Fixture page parses to title and text
- Covers: Acceptance 1 (fixture parse), T5, T7
- Type: functional
- Given https://example.pl/a serves a 2 KB HTML page, title "Ustawa o PESEL", a nav block "Menu", and a body paragraph "Tekst ustawy", and robots.txt returns 404
- When the caller fetches https://example.pl/a
- Then the page has title "Ustawa o PESEL", text containing "Tekst ustawy" and not "Menu", url https://example.pl/a, and a set fetched_at

### QA-002 Robots disallow sends no page request
- Covers: Acceptance 2, Edge Case robots disallow, Success Metric 0 page requests
- Type: functional
- Given https://example.pl/robots.txt says "User-agent: *" and "Disallow: /private"
- When the caller fetches https://example.pl/private/doc
- Then the call returns a skip result and the server saw 0 requests for /private/doc

### QA-003 Rate gap on same host
- Covers: Acceptance 3, Success Metric rate gap, Edge Case per-host rate
- Type: functional
- Given WEB_MIN_INTERVAL is 2.0 s, a fake clock, and robots.txt allows all on example.pl
- When the caller fetches https://example.pl/a and then https://example.pl/b with no clock advance
- Then the second page request starts at least 2.0 s after the first

### QA-004 Different hosts do not wait
- Covers: Edge Case per-host rate, Success Metric gap 0 s
- Type: edge
- Given WEB_MIN_INTERVAL is 2.0 s and a fake clock
- When the caller fetches https://a.example.pl/x and then https://b.example.pl/x
- Then the gap between the two page requests is 0 s and no sleep happens

### QA-005 Polish diacritics in UTF-8
- Covers: Acceptance 4, Edge Case Polish charsets
- Type: functional
- Given a UTF-8 page with body "ąęłńóśźż ĄĘŁŃÓŚŹŻ"
- When the caller fetches it
- Then the text holds "ąęłńóśźż ĄĘŁŃÓŚŹŻ" unchanged

### QA-006 Polish diacritics in windows-1250
- Covers: Acceptance 4, Edge Case Polish charsets
- Type: edge
- Given a page declared windows-1250 with the bytes for "ąęłńóśźż" in that charset
- When the caller fetches it
- Then the text holds "ąęłńóśźż" and the title keeps its Polish letters

### QA-007 Missing title
- Covers: Edge Case title missing
- Type: edge
- Given a page with a body "Treść" and no title tag
- When the caller fetches it
- Then the title is "" and the text holds "Treść"

### QA-008 Robots 404 allows
- Covers: Edge Case robots missing
- Type: edge
- Given robots.txt on example.pl returns 404
- When the caller fetches https://example.pl/a
- Then the page is returned

### QA-009 Robots 403 skips
- Covers: Edge Case robots 403
- Type: failure
- Given robots.txt on example.pl returns 403
- When the caller fetches https://example.pl/a
- Then the call returns a skip result and 0 page requests are sent

### QA-010 Robots 401 denies
- Covers: Technical Constraints robots 401
- Type: failure
- Given robots.txt on example.pl returns 401
- When the caller fetches https://example.pl/a
- Then the call returns a skip result and 0 page requests are sent

### QA-011 Robots 503 gives robots_unavailable
- Covers: Failure Mode robots unreachable, robots 5xx
- Type: failure
- Given robots.txt on example.pl returns 503
- When the caller fetches https://example.pl/a
- Then the call returns a skip result with reason robots_unavailable and 0 page requests are sent

### QA-012 Robots timeout or network error
- Covers: Failure Mode robots unreachable
- Type: failure
- Given the connection to robots.txt on example.pl fails with a network error
- When the caller fetches https://example.pl/a
- Then the call returns a skip result with reason robots_unavailable and 0 page requests are sent

### QA-013 Robots body over 512 KiB
- Covers: Technical Constraints robots cap
- Type: edge
- Given robots.txt returns 200 with a 513 KiB body
- When the caller fetches https://example.pl/a
- Then the call returns a skip result with reason robots_unavailable and 0 page requests are sent

### QA-014 Robots body at the cap
- Covers: Technical Constraints robots cap
- Type: edge
- Given robots.txt returns 200 with a 512 KiB valid body that allows all
- When the caller fetches https://example.pl/a
- Then the page is returned

### QA-015 Robots cached per host
- Covers: Edge Case robots cache
- Type: functional
- Given example.pl robots.txt allows all and the same fetcher object is used
- When the caller fetches https://example.pl/a, https://example.pl/b, and https://other.pl/a
- Then robots.txt was requested 1 time for example.pl and 1 time for other.pl

### QA-016 Skip result is a return value
- Covers: Failure Mode skip is not an exception
- Type: functional
- Given robots.txt disallows /private
- When the caller fetches https://example.pl/private
- Then no exception is raised and the result carries a reason

### QA-017 Relative redirect
- Covers: Edge Case redirects
- Type: functional
- Given https://example.pl/old answers 301 with Location "/new" and /new serves a page
- When the caller fetches https://example.pl/old
- Then the page from /new is returned

### QA-018 Cross-host redirect uses own robots and throttle
- Covers: Edge Case redirect to another host
- Type: edge
- Given https://a.pl/x redirects to https://b.pl/y, and b.pl robots.txt disallows /y
- When the caller fetches https://a.pl/x
- Then b.pl robots.txt is requested, no request for /y is sent, and the call returns a skip result or is refused

### QA-019 Cross-host redirect throttle
- Covers: Edge Case redirect to another host, per-host rate
- Type: edge
- Given WEB_MIN_INTERVAL is 2.0 s, b.pl was fetched 0.5 s ago on the fake clock, and a.pl redirects to b.pl/y
- When the caller fetches https://a.pl/x
- Then the request to b.pl/y waits until 2.0 s after the earlier b.pl request

### QA-020 Redirect to http is refused
- Covers: Edge Case redirects, Decision http hop
- Type: security
- Given https://example.pl/a answers 302 with Location http://example.pl/b
- When the caller fetches https://example.pl/a
- Then the call raises the rejection error and no request goes to http://example.pl/b

### QA-021 Three redirects allowed
- Covers: Edge Case max 3 redirects
- Type: edge
- Given /r1 redirects to /r2, /r2 to /r3, /r3 to /final, and /final serves a page
- When the caller fetches https://example.pl/r1
- Then the page from /final is returned

### QA-022 Fourth redirect refused
- Covers: Edge Case max 3 redirects
- Type: failure
- Given /r1 to /r2 to /r3 to /r4 to /final, 4 redirects in all
- When the caller fetches https://example.pl/r1
- Then the call is refused and /final is never requested

### QA-023 Redirect loop
- Covers: Edge Case max 3 redirects, negative
- Type: failure
- Given /a redirects to /b and /b redirects to /a
- When the caller fetches https://example.pl/a
- Then the call is refused after at most 3 redirects

### QA-024 Redirect to an internal host
- Covers: Technical Constraints internal addresses
- Type: security
- Given https://example.pl/a redirects to https://127.0.0.1/admin
- When the caller fetches https://example.pl/a
- Then the call is refused and no request goes to 127.0.0.1

### QA-025 PDF content type skipped
- Covers: Edge Case content type
- Type: edge
- Given https://example.pl/f.pdf returns 200 with content type application/pdf
- When the caller fetches it
- Then the call returns a skip result with reason unsupported_content_type

### QA-026 Image content type skipped
- Covers: Edge Case content type
- Type: edge
- Given https://example.pl/i.png returns 200 with content type image/png
- When the caller fetches it
- Then the call returns a skip result with reason unsupported_content_type

### QA-027 Body over the size cap
- Covers: Edge Case size cap
- Type: failure
- Given FETCH_MAX_BYTES is 1048576 and a page body is 1048577 bytes
- When the caller fetches it
- Then the call raises ResponseTooLargeError

### QA-028 Body at the size cap
- Covers: Edge Case size cap
- Type: edge
- Given FETCH_MAX_BYTES is 1048576 and a page body is exactly 1048576 bytes of valid HTML
- When the caller fetches it
- Then the page is returned

### QA-029 Page 404
- Covers: Failure Mode page 404
- Type: failure
- Given the page returns 404 and robots allows
- When the caller fetches it
- Then the call raises DocumentNotFoundError

### QA-030 Page 503
- Covers: Failure Mode 5xx
- Type: failure
- Given the page returns 503
- When the caller fetches it
- Then the call raises FetchTransportError with status 503

### QA-031 Page transport error
- Covers: Failure Mode transport error
- Type: failure
- Given the connection to the page is reset
- When the caller fetches it
- Then the call raises FetchTransportError

### QA-032 Total deadline
- Covers: Failure Mode deadline
- Type: performance
- Given FETCH_TOTAL_TIMEOUT is 5 s and the server sends 1 byte every 2 s
- When the caller fetches the page
- Then the call ends with an error within 5 s plus a small margin

### QA-033 Deadline caps a throttle wait
- Covers: Failure Mode deadline, T1
- Type: edge
- Given FETCH_TOTAL_TIMEOUT is 1 s, WEB_MIN_INTERVAL is 30 s, and the host was fetched just now
- When the caller fetches the same host again
- Then the call does not sleep past 1 s

### QA-034 No body in errors
- Covers: Failure Mode no body in errors
- Type: security
- Given a 500 reply with body "SECRET-BODY-123"
- When the caller fetches it and the error is raised
- Then the error text and the logs do not contain "SECRET-BODY-123"

### QA-035 No body in logs on success
- Covers: Failure Mode no body logged
- Type: security
- Given a 200 page with the text "SECRET-BODY-456"
- When the caller fetches it
- Then the logs do not contain "SECRET-BODY-456"

### QA-036 Http URL refused
- Covers: Technical Constraints https only
- Type: security
- Given the URL http://example.pl/a
- When the caller fetches it
- Then the call raises the rejection error and no request is sent

### QA-037 Internal host refused
- Covers: Technical Constraints internal addresses
- Type: security
- Given the URL https://localhost/a
- When the caller fetches it
- Then the call is refused and no request is sent

### QA-038 Empty URL
- Covers: negative, bad input
- Type: failure
- Given the URL ""
- When the caller fetches it
- Then the call is refused with an error and no request is sent

### QA-039 Repeated fetch of the same URL
- Covers: negative, repeated action, robots cache
- Type: edge
- Given a fetched page https://example.pl/a
- When the caller fetches the same URL a 2nd time
- Then a page is returned again and robots.txt was requested 1 time

### QA-040 1 MiB page parse time
- Covers: Success Metric 200 ms
- Type: performance
- Given a 1 MiB HTML fixture page
- When the extractor parses it on the CI runner
- Then parsing takes under 200 ms

### QA-041 No new dependency
- Covers: Success Metric 0 dependencies
- Type: functional
- Given the change is complete
- When the dependency list in pyproject.toml is compared with main
- Then the diff adds 0 runtime dependencies

### QA-042 Demo output unchanged
- Covers: T1 refactor
- Type: functional
- Given the demo fetch of a fixture page containing nav and footer text
- When the demo path parses it
- Then the output is byte-identical to the output before the change and still holds the nav text

### QA-043 Coverage and mutation gates
- Covers: Success Metric gates
- Type: functional
- Given the new module and its tests
- When the CONTRIBUTING.md coverage and mutation gates run
- Then both gates pass
