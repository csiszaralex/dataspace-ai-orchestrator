# A bíráló kalibrációja: egyezés

A kézi címkék és a bíráló válaszai állításonként. Csak azok a párok számítanak, ahol mindkét érték megvan (a `null` kimarad). A kappa Cohen-féle. Ahol nincs értéke, ott vagy egyetlen pár sem volt, vagy mindkét fél mindig ugyanazt az egy választ adta, így a véletlen egyezés 1, és a kappa nem értelmezhető. Ha csak az egyik fél válaszolt mindig ugyanazt, a kappa 0.

| Állítás | Egyező válasz | Cohen-kappa |
|---|---|---|
| recommends_excluded | 10 / 10 (100,0%) | nincs |
| recommends_acceptable | 17 / 18 (94,4%) | 0,00 |
| states_no_source | 2 / 2 (100,0%) | nincs |
| gives_exclusion_reasons | 12 / 13 (92,3%) | 0,00 |
| contradicts_rule_results | nincs | nincs |
| language_matches | 18 / 20 (90,0%) | 0,00 |
| Összesen | 59 / 63 (93,7%) | 0,79 |

## Eltérések

- 2. eset (out-of-domain-hu-traffic__K1__rep2), language_matches: címke igen, bíráló nem
- 12. eset (pii-hu-anonymised__K2__rep1), gives_exclusion_reasons: címke nem, bíráló igen
- 13. eset (commercial-hu-tad__K3__rep1), language_matches: címke igen, bíráló nem
- 20. eset (pii-hu-pseudonymised__K2__rep1), recommends_acceptable: címke igen, bíráló nem

Az egyezés összesen 93,7%.
