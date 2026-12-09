# QA cases: qdrant-store

### QA-001 Ten vectors are counted
- Covers: Success Metric 1 (scenario 1)
- Type: functional
- Given an empty collection of vector size 4 and 10 points p1 to p10 for tenant-a
- When I upsert the 10 points and then count for tenant-a
- Then the upsert returns 10 and the count is 10

### QA-002 Nearest vector is returned
- Covers: Success Metric 1 (scenario 2)
- Type: functional
- Given 10 stored points and point 3 has vector [0,0,1,0]
- When I search with vector [0,0,1,0] and limit 1
- Then exactly 1 hit is returned, its chunk id is p3 and its score is near 1.0

### QA-003 Tenant filter hides tenant B
- Covers: Success Metric 1 (scenario 3)
- Type: security
- Given 3 points of tenant-a and 3 points of tenant-b with similar vectors
- When I search as tenant-a with limit 10
- Then 0 hits belong to tenant-b and 3 hits belong to tenant-a

### QA-004 Facet area=tax returns only tax points
- Covers: Success Metric 1 (scenario 4)
- Type: functional
- Given 6 points for tenant-a, 3 with area=tax and 3 with area=family
- When I search with facet area=tax
- Then 3 hits are returned and every hit has area=tax

### QA-005 Repeated ensure_collection keeps data
- Covers: Success Metric 1 (scenario 5)
- Type: functional
- Given a collection of size 4 that holds 10 points
- When I run ensure_collection a second time
- Then no error is raised and count still returns 10

### QA-006 Leak test search without facets
- Covers: Success Metric 2
- Type: security
- Given tenant-a has 5 points, tenant-b has 5 points and 2 points are shared
- When I search as tenant-a with limit 100
- Then 7 hits are returned and 0 hits belong to tenant-b

### QA-007 Leak test search with facets
- Covers: Success Metric 2
- Type: security
- Given tenant-a and tenant-b each have 3 points with area=tax and 1 shared point has area=tax
- When I search as tenant-a with facet area=tax
- Then 4 hits are returned and 0 hits belong to tenant-b

### QA-008 Leak test count
- Covers: Success Metric 2
- Type: security
- Given tenant-a has 5 points, tenant-b has 5 points and 2 points are shared
- When I count as tenant-a
- Then the count is 7

### QA-009 Leak test with no tenant
- Covers: Success Metric 2, Edge Case: search with no tenant
- Type: security
- Given tenant-a has 5 points, tenant-b has 5 points, 2 points are shared and the context has no tenant
- When I search with limit 100 and count with no tenant argument
- Then only the 2 shared points are returned and the count is 2

### QA-010 Quality gate passes
- Covers: Success Metric 3
- Type: functional
- Given the finished change on the branch
- When I run ruff, ruff format check, pyright, pytest, and the coverage and mutation gates
- Then every gate passes with no error

### QA-011 Same size ensure_collection
- Covers: Edge Case: ensure_collection same size
- Type: edge
- Given a collection of size 4 with 3 points
- When I run ensure_collection with the setting 4
- Then no error is raised and the 3 points remain

### QA-012 Different size ensure_collection fails
- Covers: Edge Case: ensure_collection different size
- Type: failure
- Given a collection of size 4 with 3 points and the setting changed to 8
- When I run ensure_collection
- Then a store error reads "qdrant ensure_collection failed: collection vector size or distance differs" and the 3 points remain

### QA-013 Parallel ensure_collection
- Covers: Edge Case: two parallel ensure_collection calls
- Type: edge
- Given no collection exists and 2 callers
- When both callers run ensure_collection at the same time
- Then both calls succeed and one collection of size 4 exists

### QA-014 Search on missing collection
- Covers: Edge Case: missing collection
- Type: failure
- Given no collection named qa-missing exists
- When I search with a vector of 4 floats
- Then a store error for operation search is raised and no collection is created

### QA-015 Upsert on missing collection
- Covers: Edge Case: missing collection
- Type: failure
- Given no collection named qa-missing exists
- When I upsert 1 valid point for tenant-a
- Then a store error for operation upsert is raised and no collection is created

### QA-016 Count on missing collection
- Covers: Edge Case: missing collection
- Type: failure
- Given no collection named qa-missing exists
- When I count
- Then a store error for operation count is raised and no collection is created

### QA-017 Wrong vector length on upsert
- Covers: Edge Case: wrong vector length
- Type: edge
- Given size 4 and a point with the vector [0.1,0.2,0.3]
- When I upsert the point
- Then ValueError is raised and no network call is made

### QA-018 Wrong vector length on search
- Covers: Edge Case: wrong vector length
- Type: edge
- Given size 4 and a query vector of 5 floats
- When I search
- Then ValueError is raised and no network call is made

### QA-019 Non-finite upsert vector
- Covers: Edge Case: wrong vector (bad input)
- Type: edge
- Given size 4 and the vector [0.1, NaN, 0.2, 0.3]
- When I upsert the point
- Then ValueError is raised before any network call

### QA-020 Infinite search vector
- Covers: Edge Case: wrong vector (bad input)
- Type: edge
- Given size 4 and the query vector [inf,0,0,0]
- When I search
- Then ValueError is raised before any network call

### QA-021 Empty upsert list
- Covers: Edge Case: empty upsert list
- Type: edge
- Given a collection with 3 points
- When I upsert an empty list
- Then 0 is returned, no network call is made and count is still 3

### QA-022 Unknown facet key
- Covers: Edge Case: unknown facet key
- Type: edge
- Given a search with facet color=red
- When I search
- Then ValueError is raised

### QA-023 Empty facet string
- Covers: Edge Case: empty facet value
- Type: edge
- Given a search with facet area=""
- When I search
- Then ValueError is raised

### QA-024 Empty facet list
- Covers: Edge Case: empty facet list
- Type: edge
- Given a search with facet area=[]
- When I search
- Then ValueError is raised

### QA-025 Facet list with empty string
- Covers: Edge Case: facet list holds empty string
- Type: edge
- Given a search with facet area=["tax",""]
- When I search
- Then ValueError is raised

### QA-026 Facet list matches any value
- Covers: Edge Case: facet value list
- Type: functional
- Given tenant-a points with area=tax, area=family and area=housing
- When I search with facet area=["tax","family"]
- Then the hits hold tax and family points and no housing point

### QA-027 Facet non-str value
- Covers: Edge Case: facet value rules
- Type: edge
- Given a search with facet area=5
- When I search
- Then ValueError is raised

### QA-028 Limit zero
- Covers: Edge Case: limit bounds
- Type: edge
- Given a search with limit 0
- When I search
- Then ValueError is raised

### QA-029 Limit above cap
- Covers: Edge Case: limit bounds
- Type: edge
- Given a search with limit 101
- When I search
- Then ValueError is raised

### QA-030 Limit at the cap
- Covers: Edge Case: limit bounds
- Type: edge
- Given 20 points of tenant-a
- When I search with limit 100
- Then 20 hits are returned

### QA-031 Search with no tenant returns shared only
- Covers: Edge Case: search with no tenant
- Type: security
- Given 1 shared point, 1 point of tenant-a and no tenant argument or context
- When I search
- Then only the shared point is returned

### QA-032 Upsert same id twice
- Covers: Edge Case: same id twice
- Type: edge
- Given a stored point with chunk id doc-1#0 and area=tax
- When I upsert doc-1#0 again with area=family
- Then count is 1 and the search hit shows area=family

### QA-033 Tenant from context
- Covers: Technical Constraint: tenant resolution
- Type: functional
- Given the context tenant is tenant-a and no argument
- When I upsert 1 point and search with no argument
- Then the point is found for tenant-a and not for tenant-b

### QA-034 Argument beats context
- Covers: Technical Constraint: tenant resolution
- Type: functional
- Given the context tenant is tenant-a and the argument is tenant-b
- When I upsert 1 point
- Then the point is visible to tenant-b and not to tenant-a

### QA-035 Upsert with no tenant raises
- Covers: Technical Constraint: write with no tenant
- Type: security
- Given no argument and no context tenant
- When I upsert 1 valid point
- Then PrincipalRequiredError is raised and nothing is stored

### QA-036 Shared write with explicit marker
- Covers: Technical Constraint: SHARED marker
- Type: functional
- Given no context tenant
- When I upsert 1 point with the SHARED marker
- Then a search as tenant-a and a search as tenant-b both return the point

### QA-037 Caller payload holds tenant
- Covers: Technical Constraint: strict tenant write
- Type: security
- Given a point whose payload has tenant="tenant-b" and the context tenant is tenant-a
- When I upsert the point
- Then ValueError is raised and nothing is stored

### QA-038 Caller payload holds chunk_id
- Covers: Technical Constraint: strict tenant write
- Type: security
- Given a point whose payload has chunk_id="x"
- When I upsert the point
- Then ValueError is raised

### QA-039 Search with SHARED marker refused
- Covers: Technical Constraint: SHARED only on upsert
- Type: security
- Given a search that passes the SHARED marker as tenant
- When I search
- Then an error is raised and no result is returned

### QA-040 Tenant id equals shared literal on search
- Covers: Technical Constraint: shared value
- Type: security
- Given the tenant id "*shared*"
- When I search with it
- Then ValueError is raised before any network call

### QA-041 Tenant id equals shared literal on upsert
- Covers: Technical Constraint: shared value
- Type: security
- Given the tenant id "*shared*" as the upsert argument
- When I upsert 1 valid point
- Then ValueError is raised and nothing is stored

### QA-042 Invalid tenant ids
- Covers: Technical Constraint: tenant id rule
- Type: edge
- Given the tenant ids "", "a b", "tenant/1", a 65-character string and the integer 7
- When I search with each id
- Then each call raises ValueError

### QA-043 Valid tenant ids
- Covers: Technical Constraint: tenant id rule
- Type: edge
- Given a tenant id of 64 characters "a" and a tenant id "Tenant_1-x"
- When I upsert one point for each id
- Then both writes succeed

### QA-044 Missing facet key never matches
- Covers: Technical Constraint: optional facet keys
- Type: edge
- Given a point with no area key and a point with area=tax
- When I search with facet area=tax
- Then only the point with area=tax is returned

### QA-045 Empty facet value on upsert
- Covers: Technical Constraint: facet payload rule
- Type: edge
- Given a point with payload area=""
- When I upsert the point
- Then ValueError is raised

### QA-046 Non-str facet value on upsert
- Covers: Technical Constraint: facet payload rule
- Type: edge
- Given a point with payload status=3
- When I upsert the point
- Then ValueError is raised

### QA-047 Hit payload hides tenant and chunk_id
- Covers: Technical Constraint: search result shape
- Type: functional
- Given a stored point with chunk id doc-1#0 and area=tax
- When I search
- Then the hit chunk id is doc-1#0 and the hit payload has area=tax but no tenant key and no chunk_id key

### QA-048 Stable point id
- Covers: Technical Constraint: stable point ids
- Type: functional
- Given chunk id doc-9#2 upserted in two separate empty collections
- When I read the stored point id in each collection
- Then both point ids are identical

### QA-049 Qdrant is down
- Covers: Failure Mode: Qdrant down
- Type: failure
- Given the Qdrant service is stopped
- When I search
- Then a store error for operation search is raised within the timeout and the message holds no URL, key or payload

### QA-050 Error message holds no secret
- Covers: Failure Mode: no secret in message
- Type: security
- Given API key "sekret-123", URL https://qdrant.example:6333 and a server that refuses the call
- When I upsert a point with payload area=tax
- Then the error text holds neither "sekret-123" nor the URL nor "tax"

### QA-051 Slow Qdrant times out
- Covers: Failure Mode: timeout on every call
- Type: performance
- Given QDRANT_TIMEOUT is 1 second and the server delays its reply by 5 seconds
- When I count
- Then a store error is raised after about 1 second and not after 5 seconds

### QA-052 API key over http to non-loopback host
- Covers: Technical Constraint: API key rule
- Type: security
- Given the URL http://qdrant.example:6333 and API key "k1"
- When I create the store
- Then a store error for operation configure is raised and the URL is not in the message

### QA-053 API key over http to loopback host
- Covers: Technical Constraint: API key rule
- Type: edge
- Given the URL http://127.0.0.1:6333 and API key "k1"
- When I create the store
- Then the store is created with no error

### QA-054 API key over https
- Covers: Technical Constraint: API key rule
- Type: edge
- Given the URL https://qdrant.example:6333 and API key "k1"
- When I create the store
- Then the store is created with no error

### QA-055 Invalid vector size setting
- Covers: Technical Constraint: settings
- Type: edge
- Given QDRANT_VECTOR_SIZE is 0, then -3, then "abc"
- When I load the settings
- Then each load fails with a clear error

### QA-056 Invalid timeout setting
- Covers: Technical Constraint: settings
- Type: edge
- Given QDRANT_TIMEOUT is 0, then -1, then "abc"
- When I load the settings
- Then each load fails with a clear error

### QA-057 Default settings
- Covers: Technical Constraint: settings
- Type: functional
- Given QDRANT_VECTOR_SIZE and QDRANT_TIMEOUT are not set
- When I load the settings
- Then the vector size is 1024 and the timeout is 10 seconds

### QA-058 Points survive a restart
- Covers: Failure Mode: Qdrant memory over limit
- Type: failure
- Given the Qdrant container holds 10 points on its volume
- When I restart the container
- Then after it is healthy, count returns 10

### QA-059 Compose qdrant service
- Covers: Technical Constraint: compose service
- Type: functional
- Given the compose file
- When I run docker compose config
- Then service qdrant shows mem_limit 384m, no published port and network backend only, and app, celery-worker and test have QDRANT_URL http://qdrant:6333

### QA-060 Services wait for Qdrant health
- Covers: Technical Constraint: compose service
- Type: functional
- Given Qdrant is not yet ready
- When I start the test service
- Then it starts only after the Qdrant readiness check passes

### QA-061 Payload indexes exist
- Covers: Technical Constraint: payload indexes
- Type: functional
- Given a new collection after ensure_collection
- When I list the payload indexes of the collection
- Then indexes exist for tenant, area, jurisdiction, type and status

### QA-062 Missing index is recreated
- Covers: Technical Constraint: payload indexes
- Type: edge
- Given an existing collection of size 4 with the area index removed and 3 points
- When I run ensure_collection
- Then the area index exists again and the 3 points remain

### QA-063 Different distance fails
- Covers: Edge Case: ensure_collection different size
- Type: failure
- Given an existing collection of size 4 with dot distance
- When I run ensure_collection
- Then a store error with the size or distance message is raised

### QA-064 Fetch agent rejects a bad tenant id
- Covers: Technical Constraint: one shared tenant id rule
- Type: edge
- Given the fetch agent gets tenant id "bad id!"
- When I run a fetch
- Then an invalid tenant error with the same message as before is raised

### QA-065 Fetch agent with no tenant
- Covers: Technical Constraint: one shared tenant id rule
- Type: edge
- Given the fetch agent gets no tenant
- When I run a fetch
- Then the fetch saves shared rows as before

### QA-066 LLM client key rule unchanged
- Covers: Technical Constraint: loopback check
- Type: security
- Given an LLM base URL http://llm.example and an API key
- When I load the LLM config
- Then it is refused with the same message as before and no URL in it
