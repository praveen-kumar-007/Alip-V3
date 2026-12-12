-- ALIP v3: found on the first real run (30 Nov 2026). The supplied-side conflict view reported the SAME paper found
-- in the charge sheet bundle and again in a supplementary upload as a "conflict". The user's rule is the opposite:
-- a thing found in both places is not an error, both references are shown, it is counted once. The view now reports
-- a number only when it sits on two or more supplied articles of ONE book (one handing-over).
SET search_path = alip, public;

CREATE OR REPLACE VIEW v_identifier_conflict_supplied AS
SELECT e.case_id, d.id_kind, d.value_norm,
  count(DISTINCT hi.id) AS articles,
  CASE WHEN count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='original')=1
            AND count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='xerox')=count(DISTINCT hi.id)-1 THEN 'LOW (original + xerox)'
       WHEN count(DISTINCT hi.id) FILTER (WHERE hi.copy_kind='unknown')>0 THEN 'REVIEW (copy kind not known)'
       ELSE 'HIGH (two originals or two xerox)' END AS severity,
  string_agg('Book '||hi.book_id||' '||COALESCE(hi.pages,'page not recorded')||' ['||hi.copy_kind||']', '; ' ORDER BY hi.id) AS where_it_appears,
  max(cd.decision) AS decision_recorded, max(cd.decided_by) AS decided_by, max(cd.note) AS decision_note
FROM doc_identifier d
JOIN handover_item hi ON hi.id = d.handover_item_id
JOIN handover_event e ON e.id = hi.event_id
LEFT JOIN conflict_decision cd ON cd.case_id = e.case_id AND cd.side = 'supplied'
     AND cd.id_kind = d.id_kind AND cd.value_norm = d.value_norm
WHERE (d.id_kind, d.value_norm, hi.book_id) IN (
  SELECT d2.id_kind, d2.value_norm, h2.book_id FROM doc_identifier d2 JOIN handover_item h2 ON h2.id = d2.handover_item_id
  GROUP BY d2.id_kind, d2.value_norm, h2.book_id HAVING count(DISTINCT h2.id) > 1)
GROUP BY e.case_id, d.id_kind, d.value_norm
HAVING count(DISTINCT hi.id) > 1;
