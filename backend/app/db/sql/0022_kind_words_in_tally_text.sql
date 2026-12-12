-- ALIP v3: the reasons the tally wrote before 2 December 2026 named a kind by its old letter code ("of another kind
-- (M33L); the seized item is M33C"). The codes are gone (0021); the stored sentences now say the kind in words.
SET search_path = alip, public;

CREATE FUNCTION pg_temp.kind_words(t text) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM (VALUES ('M33A','object'),('M33B','vehicle'),('M33C','cheque'),('M33D','contract note'),('M33E','register'),
                                 ('M33F','minute book'),('M33G','resolution'),('M33H','bank statement'),('M33I','letter'),('M33J','photograph'),
                                 ('M33K','certificate for electronic record'),('M33L','other document'),('M33M','covering letter')) AS v(code, word)
  LOOP
    t := replace(t, r.code, r.word);
  END LOOP;
  RETURN t;
END $$;
UPDATE tally SET matched_on = pg_temp.kind_words(matched_on) WHERE matched_on ~ 'M33[A-M]';
UPDATE tally_reference SET matched_on = pg_temp.kind_words(matched_on) WHERE matched_on ~ 'M33[A-M]';
