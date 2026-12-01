BEGIN;
CREATE SCHEMA webos_invoice;

-- An edge identifies a member of one object or ordered collection. A stable
-- member ID survives reordering. Position and the member's own facts vary
-- independently of its siblings and their descendants.
CREATE TABLE webos_invoice.node (
    subject text, item uuid, path text[] CHECK(cardinality(path)<=24 AND octet_length(path::text)<=1050),
    since bigint, until bigint, slot integer CHECK(slot>=0),
    kind text NOT NULL CHECK(kind IN ('object','array','scalar','date','money','image')),
    value jsonb, day date, minor bigint, payload text REFERENCES webos_files.content, mime text,
    PRIMARY KEY(subject,item,path,since),
    FOREIGN KEY(subject,item) REFERENCES webos_files.item,
    FOREIGN KEY(subject,item,since) REFERENCES webos_files.revision(subject,id,ordinal) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(subject,item,until) REFERENCES webos_files.revision(subject,id,ordinal) DEFERRABLE INITIALLY DEFERRED,
    CHECK(until>since),
    CHECK(CASE WHEN kind='scalar' THEN value IS NOT NULL AND jsonb_typeof(value) IN ('string','number','boolean','null')
        ELSE value IS NULL END),
    CHECK((kind='date')=(day IS NOT NULL)),
    CHECK((kind='money')=(minor IS NOT NULL) AND minor BETWEEN -9007199254740991 AND 9007199254740991),
    CHECK((kind='image')=(payload IS NOT NULL AND mime IS NOT NULL)),
    CHECK((payload IS NULL)=(mime IS NULL))
);
CREATE UNIQUE INDEX invoice_current_node ON webos_invoice.node(subject,item,path) WHERE until IS NULL;

CREATE TABLE webos_invoice.file_payload (
    subject text, item uuid, path text CHECK(octet_length(path)<=512), since bigint, until bigint,
    digest text NOT NULL REFERENCES webos_files.content,
    PRIMARY KEY(subject,item,path,since),
    FOREIGN KEY(subject,item) REFERENCES webos_files.item,
    FOREIGN KEY(subject,item,since) REFERENCES webos_files.revision(subject,id,ordinal) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(subject,item,until) REFERENCES webos_files.revision(subject,id,ordinal) DEFERRABLE INITIALLY DEFERRED,
    CHECK(until>since)
);
CREATE UNIQUE INDEX invoice_current_file ON webos_invoice.file_payload(subject,item,path) WHERE until IS NULL;
ALTER TABLE webos_invoice.node ENABLE ROW LEVEL SECURITY;
ALTER TABLE webos_invoice.file_payload ENABLE ROW LEVEL SECURITY;

CREATE FUNCTION webos_invoice.civil_day(raw text) RETURNS date
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
BEGIN
    IF raw IS NULL OR raw !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN RAISE EXCEPTION 'Invalid invoice date'; END IF;
    RETURN raw::date;
END;
$$;

-- The native book uses hundredths, including for displaying a whole-yen
-- amount. All exact stored cash amounts are signed integers in this contract.
CREATE FUNCTION webos_invoice.minor_units(raw jsonb,currency text) RETURNS bigint
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE cents numeric;
BEGIN
    IF jsonb_typeof(raw) IS DISTINCT FROM 'number' THEN RAISE EXCEPTION 'Amount must be numeric'; END IF;
    cents:=(raw#>>'{}')::numeric*100;
    IF cents<>trunc(cents) OR abs(cents)>9007199254740991 OR (currency='JPY' AND mod(cents,100)<>0) THEN
        RAISE EXCEPTION 'Amount must use whole currency units of account';
    END IF;
    RETURN cents::bigint;
END;
$$;

CREATE FUNCTION webos_invoice.documents(doc jsonb)
RETURNS TABLE(year text,slot bigint,body jsonb)
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
    SELECT y,n,d FROM jsonb_each(doc#>'{backup,docs}') j(y,list)
    CROSS JOIN LATERAL jsonb_array_elements(j.list) WITH ORDINALITY x(d,n)
$$;

CREATE FUNCTION webos_invoice.valid_book(doc jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE invoice record; d jsonb; p jsonb; snap jsonb; currency text; paid bigint; cents bigint; dates text[];
BEGIN
    IF doc->'app' IS DISTINCT FROM '"invoicing"' OR doc->'version' IS DISTINCT FROM '1'
       OR doc#>'{backup,app}' IS DISTINCT FROM '"invoicing"' OR doc#>'{backup,version}' IS DISTINCT FROM '1'
       OR (doc ? 'projectId' AND (jsonb_typeof(doc->'projectId')<>'string' OR (doc->>'projectId') !~ '^[A-Za-z0-9_-]{1,128}$'))
       OR jsonb_typeof(doc->'backup') IS DISTINCT FROM 'object' OR jsonb_typeof(doc->'files') IS DISTINCT FROM 'object'
       OR jsonb_typeof(doc#>'{backup,settings}') IS DISTINCT FROM 'object'
       OR jsonb_typeof(doc#>'{backup,docs}') IS DISTINCT FROM 'object'
       OR EXISTS(SELECT FROM unnest(ARRAY['clients','items','recurring']) k WHERE jsonb_typeof(doc#>ARRAY['backup',k]) IS DISTINCT FROM 'array')
       OR coalesce(doc#>'{backup,settings,share}','null')<>'null'
       OR coalesce(doc#>>'{backup,settings,currency}','USD') !~ '^[A-Z]{3}$' THEN
        RAISE EXCEPTION 'Invalid local invoice book';
    END IF;
    IF EXISTS(SELECT FROM jsonb_each(doc#>'{backup,docs}') y WHERE y.key !~ '^[0-9]{4}$' OR jsonb_typeof(y.value)<>'array')
       OR EXISTS(SELECT FROM webos_invoice.documents(doc) r GROUP BY r.body->>'id' HAVING count(*)>1)
       OR EXISTS(SELECT FROM jsonb_array_elements(doc#>'{backup,clients}') c GROUP BY c->>'id' HAVING count(*)>1)
       OR EXISTS(SELECT FROM jsonb_array_elements(doc#>'{backup,clients}') c WHERE
                   coalesce(c->>'id','') !~ '^[A-Za-z0-9_-]{1,128}$' OR jsonb_typeof(c->'name') IS DISTINCT FROM 'string') THEN
        RAISE EXCEPTION 'Invalid document years or duplicate invoice identities';
    END IF;
    FOR invoice IN SELECT * FROM webos_invoice.documents(doc) LOOP
        d:=invoice.body;
        currency:=coalesce(d->>'currency','USD');
        IF jsonb_typeof(d)<>'object' OR coalesce(d->>'id','') !~ '^[A-Za-z0-9_-]{1,128}$'
           OR coalesce(d->>'kind','') NOT IN ('invoice','quote') OR coalesce(d->>'status','') NOT IN
                ('draft','sent','void','accepted','declined')
           OR coalesce(d->>'number','')='' OR currency !~ '^[A-Z]{3}$'
           OR jsonb_typeof(d->'items') IS DISTINCT FROM 'array' OR jsonb_typeof(d->'payments') IS DISTINCT FROM 'array'
           OR (d ? 'shareToken' AND d->>'shareToken'<>'')
           OR d->>'clientId' IS NOT NULL AND d->>'clientId'<>''
                AND NOT EXISTS(SELECT FROM jsonb_array_elements(doc#>'{backup,clients}') c WHERE c->>'id'=d->>'clientId') THEN
           RAISE EXCEPTION 'Invalid billing document or client';
        END IF;
        PERFORM webos_invoice.civil_day(d->>'issueDate');
        IF left(d->>'issueDate',4)<>invoice.year THEN RAISE EXCEPTION 'Document is filed under the wrong issue year'; END IF;
        dates:=ARRAY[d->>'dueDate',d->>'validUntil'];
        PERFORM webos_invoice.civil_day(day) FROM unnest(dates) day WHERE coalesce(day,'')<>'';
        IF EXISTS(SELECT FROM jsonb_array_elements(d->'items') line WHERE jsonb_typeof(line)<>'object'
            OR coalesce(jsonb_typeof(line->'qty'),'') NOT IN ('number','string')
            OR coalesce(jsonb_typeof(line->'rate'),'') NOT IN ('number','string')
            OR coalesce(nullif(line->>'qty',''),'0') !~ '^-?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
            OR coalesce(nullif(line->>'rate',''),'0') !~ '^-?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$') THEN
            RAISE EXCEPTION 'Invalid invoice line';
        END IF;
        IF EXISTS(SELECT FROM jsonb_array_elements((d->'payments')||coalesce(d->'trashedPayments','[]')) a
            GROUP BY a->>'id' HAVING count(*)>1) THEN RAISE EXCEPTION 'Duplicate receipt identity'; END IF;
        paid:=0;
        FOR p IN SELECT v FROM jsonb_array_elements((d->'payments')||coalesce(d->'trashedPayments','[]'))
             WITH ORDINALITY entries(v,n) ORDER BY n LOOP
            IF coalesce(p->>'id','') !~ '^[A-Za-z0-9_-]{1,128}$' OR coalesce(p->>'number','')=''
               OR d->>'kind'<>'invoice' THEN RAISE EXCEPTION 'Invalid invoice receipt'; END IF;
            PERFORM webos_invoice.civil_day(p->>'date');
            cents:=webos_invoice.minor_units(p->'amount',currency);
            IF cents=0 THEN RAISE EXCEPTION 'Receipt amount must be nonzero'; END IF;
            IF p->>'deletedAt' IS NULL THEN paid:=paid+cents; END IF;
            snap:=p->'receiptSnapshot';
            IF snap IS NOT NULL AND (snap->>'currency' IS DISTINCT FROM currency
                OR coalesce(snap->>'invoiceNumber','')=''
                OR webos_invoice.minor_units(snap->'total',currency)-webos_invoice.minor_units(snap->'paid',currency)
                    <>webos_invoice.minor_units(snap->'balance',currency)) THEN
                RAISE EXCEPTION 'Receipt snapshot does not balance';
            END IF;
        END LOOP;
        IF paid<0 THEN RAISE EXCEPTION 'Refunds exceed receipts'; END IF;
    END LOOP;
END;
$$;

CREATE FUNCTION webos_invoice.fragments(doc jsonb)
RETURNS TABLE(path text[],slot integer,kind text,value jsonb)
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
    WITH RECURSIVE tree(path,slot,data) AS (
        SELECT ARRAY[]::text[],NULL::integer,doc
        UNION ALL
        SELECT t.path||e.key,e.slot,e.data FROM tree t
        CROSS JOIN LATERAL (
            SELECT 'k:'||name,NULL::integer,val
                FROM jsonb_each(CASE WHEN jsonb_typeof(t.data)='object' THEN t.data ELSE '{}' END) signs(name,val)
            UNION ALL
            SELECT CASE WHEN v->>'id' ~ '^[A-Za-z0-9_-]{1,128}$' AND count(*) OVER(PARTITION BY v->>'id')=1
                THEN 'i:'||(v->>'id') ELSE 'n:'||n::text END,n::integer,v
                FROM jsonb_array_elements(CASE WHEN jsonb_typeof(t.data)='array' THEN t.data ELSE '[]' END)
                    WITH ORDINALITY elements(v,n)
        ) e(key,slot,data)
        WHERE cardinality(t.path)<25
    )
    SELECT path,slot,CASE
        WHEN jsonb_typeof(data) IN ('object','array') THEN jsonb_typeof(data)
        WHEN path[cardinality(path)]='k:logo' AND data#>>'{}' LIKE 'data:%' THEN 'image'
        WHEN jsonb_typeof(data)='string' AND data#>>'{}' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
             AND path[cardinality(path)]=ANY(ARRAY['k:date','k:issueDate','k:dueDate','k:validUntil','k:nextDue','k:startDate','k:endDate'])
             THEN 'date'
        WHEN (path[cardinality(path)]='k:amount' AND path && ARRAY['k:payments','k:trashedPayments'])
             OR (path && ARRAY['k:receiptSnapshot'] AND path[cardinality(path)]=ANY(ARRAY['k:total','k:paid','k:balance']))
             THEN 'money'
        ELSE 'scalar' END,value.data
    FROM tree value
$$;

CREATE FUNCTION webos_invoice.keep_bytes(raw bytea) RETURNS text
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE checksum text:=encode(sha256(raw),'hex');
BEGIN
    INSERT INTO webos_files.content(bytes) VALUES(raw) ON CONFLICT(digest) DO NOTHING;
    IF NOT EXISTS(SELECT FROM webos_files.content c WHERE c.digest=checksum AND c.bytes=raw) THEN
        RAISE EXCEPTION 'Attachment digest does not identify the submitted bytes';
    END IF;
    RETURN checksum;
END;
$$;

CREATE FUNCTION webos_invoice.store_files(who text,file_id uuid,edition bigint,doc jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE attachment record; raw bytea; digests jsonb:='{}';
BEGIN
    FOR attachment IN
        WITH metadata AS (
            SELECT a->>'path' AS path,a->'size' AS size,a->>'id' AS attachment_id,
                   regexp_replace(d.body->>'id','[^a-zA-Z0-9]','','g') AS invoice_id
            FROM webos_invoice.documents(doc) d CROSS JOIN LATERAL jsonb_array_elements(d.body->'attachments') a
        )
        SELECT m.*,f.key,f.value FROM metadata m FULL JOIN jsonb_each(doc->'files') f ON m.path=f.key
    LOOP
        IF attachment.path IS NULL OR attachment.key IS NULL OR attachment.path ~ '[[:cntrl:]\\]'
           OR coalesce(attachment.attachment_id,'') !~ '^[A-Za-z0-9_-]{1,128}$'
           OR NOT starts_with(attachment.path,'invoicing-data/attachments/'||
               coalesce(nullif(left(attachment.invoice_id,40),''),'x')||'/')
           OR split_part(attachment.path,'/',4) IN ('','.','..') OR array_length(string_to_array(attachment.path,'/'),1)<>4
           OR jsonb_typeof(attachment.value)<>'string' OR digests ? attachment.path THEN
           RAISE EXCEPTION 'Missing, duplicate or unreferenced invoice attachment';
        END IF;
        raw:=decode(attachment.value#>>'{}','base64');
        IF octet_length(raw)>10485760 OR attachment.size IS DISTINCT FROM to_jsonb(octet_length(raw))
            OR replace(encode(raw,'base64'),chr(10),'') IS DISTINCT FROM attachment.value#>>'{}' THEN
            RAISE EXCEPTION 'Attachment bytes differ from submitted metadata';
        END IF;
        digests:=jsonb_set(digests,ARRAY[attachment.path],to_jsonb(webos_invoice.keep_bytes(raw)));
    END LOOP;
    UPDATE webos_invoice.file_payload a SET until=edition WHERE (a.subject,a.item)=(who,file_id)
        AND a.until IS NULL AND a.digest IS DISTINCT FROM digests->>a.path;
    INSERT INTO webos_invoice.file_payload(subject,item,path,since,digest)
    SELECT who,file_id,p.key,edition,p.value FROM jsonb_each_text(digests) p
    WHERE NOT EXISTS(SELECT FROM webos_invoice.file_payload a WHERE (a.subject,a.item,a.path)=(who,file_id,p.key) AND a.until IS NULL);
END;
$$;

CREATE FUNCTION webos_invoice.read_native(who text,file_id uuid,edition bigint)
RETURNS jsonb LANGUAGE plpgsql STABLE SET search_path=pg_catalog SET jit=off AS $$
DECLARE rows jsonb; layer jsonb:='{}'; depth integer; height integer; files jsonb;
BEGIN
    SELECT max(cardinality(n.path)),jsonb_agg(jsonb_build_object('path',n.path,'slot',n.slot,'kind',n.kind,'value',
        CASE n.kind WHEN 'date' THEN to_jsonb(to_char(n.day,'YYYY-MM-DD'))
            WHEN 'money' THEN to_jsonb(n.minor::numeric/100)
            WHEN 'image' THEN to_jsonb('data:'||n.mime||';base64,'||replace(encode(img.bytes,'base64'),chr(10),''))
            ELSE n.value END))
    INTO height,rows FROM webos_invoice.node n LEFT JOIN webos_files.content img ON img.digest=n.payload
    WHERE (n.subject,n.item)=(who,file_id) AND n.since<=edition AND (n.until IS NULL OR n.until>edition);
    IF height IS NULL THEN RAISE EXCEPTION 'Missing accepted Invoicing edition'; END IF;
    FOR depth IN REVERSE height..0 LOOP
        WITH nodes AS MATERIALIZED (SELECT * FROM jsonb_to_recordset(rows) AS n(path text[],slot integer,kind text,value jsonb)),
        children AS (
            SELECT n.path[1:depth] AS parent,
                jsonb_object_agg(substr(n.path[depth+1],3),layer->n.path::text)
                    FILTER(WHERE n.slot IS NULL) AS object_members,
                jsonb_agg(layer->n.path::text ORDER BY n.slot) FILTER(WHERE n.slot IS NOT NULL) AS array_members
            FROM nodes n WHERE cardinality(n.path)=depth+1 GROUP BY 1
        )
        SELECT coalesce(jsonb_object_agg(n.path::text,CASE n.kind WHEN 'object' THEN coalesce(c.object_members,'{}')
                 WHEN 'array' THEN coalesce(c.array_members,'[]') ELSE coalesce(n.value,'null') END),'{}')
        INTO layer FROM nodes n LEFT JOIN children c ON c.parent=n.path WHERE cardinality(n.path)=depth;
    END LOOP;
    SELECT coalesce(jsonb_object_agg(f.path,replace(encode(c.bytes,'base64'),chr(10),'')),'{}')
    INTO files FROM webos_invoice.file_payload f JOIN webos_files.content c USING(digest)
    WHERE (f.subject,f.item)=(who,file_id) AND f.since<=edition AND (f.until IS NULL OR f.until>edition);
    RETURN (layer->'{}')||jsonb_build_object('files',files);
END;
$$;

CREATE FUNCTION webos_invoice.write_native(who text,file_id uuid,edition bigint,doc jsonb)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog SET jit=off AS $$
DECLARE fragments jsonb; image record; raw bytea; images jsonb:='{}'; old_doc jsonb;
BEGIN
    PERFORM webos_invoice.valid_book(doc);
    IF EXISTS(SELECT FROM webos_invoice.node n WHERE (n.subject,n.item,n.path)=(who,file_id,ARRAY[]::text[]) AND n.until IS NULL) THEN
        old_doc:=webos_invoice.read_native(who,file_id,edition-1);
        IF old_doc->>'projectId' IS NOT NULL AND old_doc->>'projectId' IS DISTINCT FROM doc->>'projectId' THEN
            RAISE EXCEPTION 'Invoicing project identity cannot change';
        END IF;
        IF EXISTS(SELECT FROM webos_invoice.documents(old_doc) prior JOIN webos_invoice.documents(doc) next
            ON prior.body->>'id'=next.body->>'id'
            WHERE jsonb_array_length((prior.body->'payments')||coalesce(prior.body->'trashedPayments','[]'))>0
                AND coalesce(prior.body->>'currency','USD') IS DISTINCT FROM coalesce(next.body->>'currency','USD')) THEN
            RAISE EXCEPTION 'An invoice with receipt history cannot change currency';
        END IF;
        IF EXISTS(SELECT FROM webos_invoice.documents(old_doc) prior JOIN webos_invoice.documents(doc) next
            ON prior.body->>'id'=next.body->>'id'
            CROSS JOIN LATERAL jsonb_array_elements((prior.body->'payments')||coalesce(prior.body->'trashedPayments','[]')) a
            JOIN LATERAL jsonb_array_elements((next.body->'payments')||coalesce(next.body->'trashedPayments','[]')) b
               ON a->>'id'=b->>'id'
            WHERE a->'receiptSnapshot' IS NOT NULL AND a-'deletedAt' IS DISTINCT FROM b-'deletedAt') THEN
            RAISE EXCEPTION 'An issued receipt keeps its amount and details';
        END IF;
    END IF;
    SELECT jsonb_agg(to_jsonb(r)) INTO fragments FROM webos_invoice.fragments(doc-'files') r;
    FOR image IN SELECT * FROM jsonb_to_recordset(fragments) f(path text[],kind text,value jsonb) WHERE f.kind='image' LOOP
        IF image.value#>>'{}' !~ '^data:image/(png|jpeg|webp|gif|svg[+]xml);base64,[A-Za-z0-9+/]+={0,2}$'
            OR length(image.value#>>'{}')>90000 THEN RAISE EXCEPTION 'Invalid embedded invoice logo'; END IF;
        raw:=decode(split_part(image.value#>>'{}',',',2),'base64');
        IF replace(encode(raw,'base64'),chr(10),'') IS DISTINCT FROM split_part(image.value#>>'{}',',',2) THEN
            RAISE EXCEPTION 'Invoice logo encoding differs from its bytes';
        END IF;
        images:=jsonb_set(images,ARRAY[image.path::text],to_jsonb(webos_invoice.keep_bytes(raw)));
    END LOOP;
    WITH incoming AS MATERIALIZED(
        SELECT p.path,p.slot,p.kind,CASE WHEN p.kind='scalar' THEN coalesce(p.value,'null') END AS value,
            CASE WHEN p.kind='date' THEN webos_invoice.civil_day(p.value#>>'{}') END AS day,
            CASE WHEN p.kind='money' THEN webos_invoice.minor_units(p.value,NULL) END AS minor,
            images->>p.path::text AS payload,
            CASE WHEN p.kind='image' THEN split_part(substr(p.value#>>'{}',6),';',1) END AS mime
        FROM jsonb_to_recordset(fragments) AS p(path text[],slot integer,kind text,value jsonb)
    ), ended AS (
        UPDATE webos_invoice.node n SET until=edition
        WHERE (n.subject,n.item)=(who,file_id) AND n.until IS NULL AND NOT EXISTS(
            SELECT FROM incoming p WHERE p.path=n.path AND (n.slot,n.kind,n.value,n.day,n.minor,n.payload,n.mime)
                IS NOT DISTINCT FROM (p.slot,p.kind,p.value,p.day,p.minor,p.payload,p.mime))
        RETURNING n.path
    )
    INSERT INTO webos_invoice.node(subject,item,path,since,slot,kind,value,day,minor,payload,mime)
    SELECT who,file_id,p.path,edition,p.slot,p.kind,p.value,p.day,p.minor,p.payload,p.mime
    FROM incoming p LEFT JOIN ended e USING(path) WHERE e.path IS NOT NULL OR NOT EXISTS(
        SELECT FROM webos_invoice.node n WHERE (n.subject,n.item,n.path)=(who,file_id,p.path) AND n.until IS NULL);
    PERFORM webos_invoice.store_files(who,file_id,edition,doc);
EXCEPTION WHEN data_exception OR integrity_constraint_violation OR raise_exception THEN
    RAISE EXCEPTION 'Invalid Invoicing book (%).',SQLERRM USING ERRCODE='22023';
END;
$$;

CREATE VIEW webos_invoice.native_editions AS
    SELECT r.subject AS owner_subject,r.id AS item,r.ordinal,n.value#>>'{}' AS document_key
    FROM webos_files.revision r JOIN webos_invoice.node n ON (n.subject,n.item,n.path)=(r.subject,r.id,ARRAY['k:projectId'])
        AND n.since<=r.ordinal AND (n.until IS NULL OR n.until>r.ordinal)
    WHERE r.codec='invoicing/1-json-1';
INSERT INTO webos_files.project_codec VALUES('invoicing/1-json-1','invoicing','webos_invoice','write_native','read_native');
INSERT INTO webos_files.project_extension VALUES('.invoicebook','invoicing/1-json-1');
INSERT INTO webos_teams.document_format VALUES('invoicing','.invoicebook','webos_invoice.native_editions'::regclass);
INSERT INTO webos_teams.command VALUES('invoicing','invoicing.read-project'),('invoicing','invoicing.edit-project');
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA webos_invoice FROM PUBLIC;
COMMIT;
