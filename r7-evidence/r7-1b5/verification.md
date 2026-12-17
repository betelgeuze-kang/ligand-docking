# R7-1B REV5 synthetic verification (r7-1b5-correspondence/1.0.0)

| case | atoms | status | graph scope | exhaustive | visited | total | best (A) | second (A) | gap (A) | eligibility |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| carboxylate_16_sym | 16 | AMBIGUOUS_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 2 | 0.0000 | 0.0000 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_16_asym | 16 | UNIQUE_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 2 | 0.0000 | 0.7128 | 0.7128 | PRIMARY |
| carboxylate_29_sym | 29 | AMBIGUOUS_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 12 | 0.0000 | 0.0000 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_29_asym | 29 | UNIQUE_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 12 | 0.0000 | 0.5344 | 0.5344 | PRIMARY |
| chain_18 | 18 | AMBIGUOUS_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 512 | 0.0000 | 0.0000 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| chain_24 | 24 | AMBIGUOUS_MAPPING | ELEMENT_CONNECTIVITY_PRESERVING | True | 2 | 4096 | 0.0000 | 0.0000 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| chain_18_budget_1 | 18 | UNIQUENESS_UNVERIFIED | ELEMENT_CONNECTIVITY_PRESERVING | False | 1 | 512 | 0.0000 | - | - | UNIQUENESS_UNVERIFIED |
| chain_18_element_only | 18 | ELEMENT_ONLY_MAPPING | ELEMENTS_ONLY | False | 20000 | 6402373705728000 | 0.0000 | 0.3333 | 0.3333 | SENSITIVITY_ELEMENT_ONLY |
| composition_mismatch_24 | 24 | INVALID_MAPPING | ELEMENTS_ONLY | False | 0 | - | - | - | - | EXCLUDED_INVALID_MAPPING |

## Visit-order invariance

- samples `[1.0, 1.05, 0.1]` under four enumeration orders: statuses ['UNIQUE_MAPPING'], gaps [0.9], best [0.1].

## Reference permutation

- direct `UNIQUE_MAPPING` gap 0.5344; permuted `UNIQUE_MAPPING` gap 0.5344; same verdict: True.

Element-only inputs are reported as `ELEMENT_ONLY_MAPPING` and never become PRIMARY.
