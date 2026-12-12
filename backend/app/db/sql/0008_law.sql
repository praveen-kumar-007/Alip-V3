-- ALIP v3 law tables (prompts Step 20; architecture Appendix A and section 14.1).
-- EVERY row is loaded with verified = false. The numbers below are copied from Appendix A of
-- docs/spec/ALIP_v3_Architecture.pdf (pages 51-52), which itself marks them [verify]. Nothing here was
-- written from memory. A lawyer must check each mapping against the bare Act and set verified = true.
SET search_path = alip, public;

CREATE TABLE statute_section (
  id serial PRIMARY KEY,
  act text NOT NULL CHECK (act IN ('IPC','CrPC','Evidence Act','BNS','BNSS','BSA','Other')),
  section text NOT NULL,
  title text,
  new_act text CHECK (new_act IN ('BNS','BNSS','BSA')),
  new_section text,                             -- the corresponding section of the 2023 code, as given by the source
  alip_parts int[] NOT NULL DEFAULT '{}',
  verified boolean NOT NULL DEFAULT false,
  verified_by text, verified_at timestamptz,
  source text NOT NULL,
  UNIQUE (act, section),
  CHECK (NOT verified OR (verified_by IS NOT NULL AND verified_at IS NOT NULL))
);

INSERT INTO statute_section (act, section, title, new_act, new_section, alip_parts, source) VALUES
 -- A.2 Other CrPC sections used
 ('CrPC','41, 41A, 41B','Arrest without warrant; notice of appearance; procedure of arrest','BNSS','35, 36','{17}','Architecture PDF, Appendix A.2'),
 ('CrPC','50, 57','Grounds of arrest; production within 24 hours','BNSS','47, 58','{17}','Architecture PDF, Appendix A.2'),
 ('CrPC','53','Medical examination of an accused','BNSS','51','{19}','Architecture PDF, Appendix A.2'),
 ('CrPC','82','Proclamation for a person absconding','BNSS','84','{9}','Architecture PDF, Appendix A.2'),
 ('CrPC','91, 93','Summons or order to produce a document or thing; search warrant','BNSS','94, 96','{16,21}','Architecture PDF, Appendix A.2'),
 ('CrPC','100','Search before independent witnesses (panchas)','BNSS','103','{16}','Architecture PDF, Appendix A.2'),
 ('CrPC','102','Power of police to seize property; report to the Magistrate','BNSS','106','{10,16}','Architecture PDF, Appendix A.2'),
 ('CrPC','154','First information report','BNSS','173','{5,6}','Architecture PDF, Appendix A.2'),
 ('CrPC','157, 158','Report to the Magistrate; report through a superior officer','BNSS','176, 177','{6,23}','Architecture PDF, Appendix A.2'),
 ('CrPC','160','Police power to require attendance of witnesses','BNSS','179','{13}','Architecture PDF, Appendix A.2'),
 ('CrPC','161, 162','Examination of witnesses by police; use of such statements','BNSS','180, 181','{13}','Architecture PDF, Appendix A.2'),
 ('CrPC','164','Recording of confessions and statements by a Magistrate','BNSS','183','{13}','Architecture PDF, Appendix A.2'),
 ('CrPC','165','Search by police officer','BNSS','185','{16}','Architecture PDF, Appendix A.2'),
 ('CrPC','167','Remand; police custody up to 15 days; default bail at 60 or 90 days','BNSS','187','{17}','Architecture PDF, Appendix A.2'),
 ('CrPC','169','Release of accused when evidence is deficient','BNSS','189','{9}','Architecture PDF, Appendix A.2'),
 ('CrPC','170','Case sent to the Magistrate when evidence is sufficient','BNSS','190','{8}','Architecture PDF, Appendix A.2'),
 ('CrPC','172','Diary of proceedings in investigation','BNSS','192','{20}','Architecture PDF, Appendix A.2'),
 ('CrPC','173','Report of police officer on completion of investigation','BNSS','193','{3,4,23}','Architecture PDF, Appendix A.2'),
 ('CrPC','190, 209','Cognizance by the Magistrate; commitment to the Court of Session','BNSS','210, 232','{4,23}','Architecture PDF, Appendix A.2'),
 ('CrPC','197','Prosecution of judges and public servants (sanction)','BNSS','218','{22}','Architecture PDF, Appendix A.2'),
 ('CrPC','207','Supply of copies of police report and documents to the accused','BNSS','230','{1,21}','Architecture PDF, Appendix A.2'),
 ('CrPC','228, 240','Framing of charge (Sessions trial; warrant case)','BNSS','251, 263','{12}','Architecture PDF, Appendix A.2'),
 ('CrPC','267','Production of a prisoner by warrant','BNSS','303','{17}','Architecture PDF, Appendix A.2'),
 ('CrPC','293','Reports of government scientific experts','BNSS','329','{14}','Architecture PDF, Appendix A.2'),
 -- A.3 Evidence Act, 1872
 ('Evidence Act','9','Facts necessary to explain or introduce relevant facts, including identification','BSA','7','{18}','Architecture PDF, Appendix A.3'),
 ('Evidence Act','25, 26','Confession to a police officer or in police custody is not provable against the accused','BSA','23(1)','{13}','Architecture PDF, Appendix A.3'),
 ('Evidence Act','27','How much of an accused''s information leading to discovery may be proved','BSA','23(2)','{13}','Architecture PDF, Appendix A.3'),
 ('Evidence Act','45','Opinions of experts','BSA','39','{14}','Architecture PDF, Appendix A.3'),
 ('Evidence Act','65B','Admissibility of electronic records and the certificate','BSA','63','{15}','Architecture PDF, Appendix A.3'),
 -- A.4 Offence sections seen in Navsari and Valsad
 ('IPC','34','Acts done by several persons in furtherance of common intention','BNS','3(5)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','114','Abettor present when offence is committed','BNS','54','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','120B','Criminal conspiracy','BNS','61(2)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','406','Criminal breach of trust','BNS','316(2)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','409','Criminal breach of trust by public servant, banker, merchant or agent','BNS','316(5)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','420','Cheating and dishonestly inducing delivery of property','BNS','318(4)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','421','Dishonest or fraudulent removal or concealment of property to prevent distribution among creditors','BNS','320','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','422','Dishonestly or fraudulently preventing a debt being made available for creditors','BNS','321','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','423','Dishonest or fraudulent execution of a deed of transfer containing a false statement of consideration','BNS','322','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','465','Punishment for forgery','BNS','336(2)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','467','Forgery of valuable security, will, etc.','BNS','338','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','468','Forgery for the purpose of cheating','BNS','336(3)','{7}','Architecture PDF, Appendix A.4'),
 ('IPC','471','Using as genuine a forged document','BNS','340(2)','{7}','Architecture PDF, Appendix A.4');

-- Sections met in the papers that the table does not hold: the list delivered to the lawyer (Step 20 gate).
CREATE TABLE statute_not_found (
  id serial PRIMARY KEY,
  act text NOT NULL, section text NOT NULL,
  case_id int REFERENCES court_case, book_id int REFERENCES book, page_ref int,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (act, section)
);
