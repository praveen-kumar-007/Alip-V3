-- Seed of alip.segment_code: 54 rows = 47 in family M (M01-M32, M29A, M29B, M33A-M33M) + 7 in family X.
-- SOURCE: docs/spec/ALIP_v3_Architecture.pdf chapter 11 (names and part numbers of M01-M32), section 3.1
-- (X01-X06, X99), section 16.4 (M33A-M33M). The original seed_segment_codes.sql was not supplied with the
-- specification, so this file is REBUILT from those chapters; the counts are asserted by the test suite
-- (54 rows, 47 M, 7 X, 33 required).
-- Required codes: M01-M32 minus M29 (not required once split) plus M29A and M29B = 33.
-- Form columns (status but no pages of their own): M04-M08 and M10.
SET search_path = alip;

INSERT INTO segment_code (code, family, side, name, part_nos, is_required, in_form_column) VALUES
 ('M01','M','report','Forwarding report to APP / Magistrate',                         '{1}',        true,  false),
 ('M02','M','report','Charge-sheet form (number, date, type, dispatch)',              '{3,4,5,23}', true,  false),
 ('M03','M','report','FIR / station-diary extract',                                   '{6}',        true,  false),
 ('M04','M','report','Accused sent up, with arrest and custody status',               '{8}',        true,  true),
 ('M05','M','report','Accused NOT sent up, with reasons',                             '{9}',        true,  true),
 ('M06','M','report','Sections of law charged',                                       '{7}',        true,  true),
 ('M07','M','report','Brief facts / role of each accused',                            '{12}',       true,  true),
 ('M08','M','report','List of witnesses',                                             '{11}',       true,  true),
 ('M09','M','report','List of documents (index)',                                     '{1}',        true,  false),
 ('M10','M','report','Property seized / muddamal entry in form',                      '{10}',       true,  true),
 ('M11','M','report','Written complaint',                                             '{21}',       true,  false),
 ('M12','M','report','Complaint schedules',                                           '{21}',       true,  false),
 ('M13','M','report','Complainant''s documents',                                      '{21}',       true,  false),
 ('M14','M','report','Witness statements (S.161 CrPC / S.180 BNSS)',                  '{13}',       true,  false),
 ('M15','M','report','Statements of listed institutional witnesses',                  '{13}',       true,  false),
 ('M16','M','report','Statements before a Magistrate (S.164 CrPC / S.183 BNSS)',      '{13}',       true,  false),
 ('M17','M','report','Statements of the accused',                                     '{13}',       true,  false),
 ('M18','M','report','Arrest record',                                                 '{17}',       true,  false),
 ('M19','M','report','Remand applications, orders, warrants',                         '{17}',       true,  false),
 ('M20','M','report','Medical examination of accused in custody',                     '{19}',       true,  false),
 ('M21','M','report','Spot panchnama',                                                '{16}',       true,  false),
 ('M22','M','report','Search panchnama',                                              '{16}',       true,  false),
 ('M23','M','report','Seizure panchnama',                                             '{16}',       true,  false),
 ('M24','M','report','Specimen-signature panchnama',                                  '{16}',       true,  false),
 ('M25','M','report','Seizure receipts / malkhana / chain of custody',                '{16}',       true,  false),
 ('M26','M','report','Request to handwriting expert',                                 '{14}',       true,  false),
 ('M27','M','report','Handwriting expert''s opinion',                                 '{14}',       true,  false),
 ('M28','M','report','Bank / RBI / SEBI documentary evidence',                        '{21}',       true,  false),
 ('M29','M','report','S.65B certificate / prosecution sanction (group; split into M29A and M29B)', '{15,22}', false, false),
 ('M29A','M','report','Section 65B certificate (S.63 BSA) for electronic records',    '{15}',       true,  false),
 ('M29B','M','report','Prosecution sanction',                                         '{22}',       true,  false),
 ('M30','M','report','Bail papers in the bundle',                                     '{17}',       true,  false),
 ('M31','M','report','Identification parade (TIP)',                                   '{18}',       true,  false),
 ('M32','M','report','Case diary (S.172 CrPC / S.192 BNSS)',                          '{20}',       true,  false),
 -- M33A-M33M: kinds of seized or supplied things (were H01-H13 until 30 Nov 2026). Never required.
 ('M33A','M','supplied','Physical object (hardware): CD, pen drive, floppy, hard disk, mobile, computer', '{}', false, false),
 ('M33B','M','supplied','Vehicle and other physical object',                          '{}',         false, false),
 ('M33C','M','supplied','Cheque',                                                     '{}',         false, false),
 ('M33D','M','supplied','Contract note',                                              '{}',         false, false),
 ('M33E','M','supplied','Register',                                                   '{}',         false, false),
 ('M33F','M','supplied','Minute book',                                                '{}',         false, false),
 ('M33G','M','supplied','Resolution',                                                 '{}',         false, false),
 ('M33H','M','supplied','Bank account statement',                                     '{}',         false, false),
 ('M33I','M','supplied','Letter and email',                                           '{}',         false, false),
 ('M33J','M','supplied','Photographs',                                                '{}',         false, false),
 ('M33K','M','supplied','Certificate for electronic record',                          '{}',         false, false),
 ('M33L','M','supplied','Other documents',                                            '{}',         false, false),
 ('M33M','M','supplied','Covering letter and receipt',                                '{}',         false, false),
 -- X codes: papers that fit no M code. X99 is a work queue and must be empty before a book is finished.
 ('X01','X','report','Other papers',                                                  '{}',         false, false),
 ('X02','X','report','Blank pages',                                                   '{}',         false, false),
 ('X03','X','report','Duplicate pages',                                               '{}',         false, false),
 ('X04','X','report','Police letters about reports',                                  '{}',         false, false),
 ('X05','X','report','Another agency''s papers',                                      '{}',         false, false),
 ('X06','X','report','Court papers',                                                  '{}',         false, false),
 ('X99','X','report','Unclassified (work queue; must be empty before a book is finished)', '{}',    false, false);
