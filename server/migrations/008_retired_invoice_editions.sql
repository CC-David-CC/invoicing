BEGIN;

CREATE VIEW webos_invoice.routed_time_event AS
SELECT r.route,r.owner_subject,o.event_id FROM webos_invoice.time_route r
JOIN webos_time.approval_book b ON (b.business,b.owner_subject,b.item)=(r.business,r.owner_subject,r.source_item)
JOIN webos_time.work_event e ON (e.owner_subject,e.item,e.project_key,e.currency)=(b.owner_subject,b.item,r.work_project,r.currency)
JOIN webos_time.billing_outbox o USING(event_id);
REVOKE ALL ON webos_invoice.routed_time_event FROM PUBLIC;

CREATE OR REPLACE FUNCTION webos_invoice.release_unused_time_route() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF starts_with(OLD.native_key,'projects:') THEN
        DELETE FROM webos_invoice.time_route r
        WHERE (r.owner_subject,r.source_item,r.work_project)=(OLD.subject,OLD.item,OLD.native_key)
          AND NOT EXISTS(SELECT FROM webos_invoice.time_delivery d WHERE d.route=r.route)
          AND NOT EXISTS(SELECT FROM webos_invoice.routed_time_event e WHERE e.route=r.route);
    END IF;
    RETURN OLD;
END;
$$;

-- The lifetime decision holds the owner's account row while evaluating this
-- gate. Signed Files writes already hold a shared lock on that same row.
-- Keep existing authority available while approved routed work can still post.
CREATE FUNCTION webos_invoice.wait_for_approved_billing() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF EXISTS (
        SELECT FROM webos_invoice.routed_time_event e WHERE e.owner_subject=NEW.subject
          AND NOT EXISTS(SELECT FROM webos_invoice.time_delivery d WHERE d.event=e.event_id)
    ) OR EXISTS (
        SELECT FROM webos_teams.project p JOIN webos_accounting.route r
            ON (r.business,r.source_project,r.purpose)=(p.business,p.project,'invoice')
        JOIN webos_accounting.event e USING(route)
        WHERE p.owner_subject=NEW.subject AND p.kind='invoicing'
          AND NOT EXISTS(SELECT FROM webos_accounting.delivery d WHERE d.event=e.event)
    ) THEN
        RAISE EXCEPTION 'Approved billing is still awaiting delivery' USING ERRCODE='P4805';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION webos_invoice.wait_for_approved_billing() FROM PUBLIC;
CREATE TRIGGER wait_for_approved_billing BEFORE INSERT ON webos_ledger.retired
FOR EACH ROW EXECUTE FUNCTION webos_invoice.wait_for_approved_billing();

-- Issuance, subsequent receipt updates and recorded cancellations are native
-- history even when the book was never routed to Accounting.
CREATE VIEW webos_invoice.receipt_editions AS
WITH issued_spans AS NOT MATERIALIZED (
    SELECT n.subject,n.item,n.path[1:4] AS document,n.since,n.until
    FROM webos_invoice.node n
    WHERE n.path[1:2]=ARRAY['k:backup','k:docs'] AND cardinality(n.path)=5 AND n.path[5]='k:status'
      AND n.value IN ('"sent"'::jsonb,'"void"'::jsonb,'"accepted"'::jsonb,'"declined"'::jsonb)
)
SELECT s.subject,s.item,b.ordinal FROM issued_spans s
CROSS JOIN LATERAL unnest(ARRAY[s.since,s.until]) b(ordinal) WHERE b.ordinal IS NOT NULL
UNION
SELECT n.subject,n.item,b.ordinal FROM webos_invoice.node n
CROSS JOIN LATERAL unnest(ARRAY[n.since,n.until]) b(ordinal)
WHERE b.ordinal IS NOT NULL AND n.path[1:2]=ARRAY['k:backup','k:docs']
  AND cardinality(n.path)>=5
  AND ((cardinality(n.path)>5 AND n.path[5] IN ('k:payments','k:trashedPayments')) OR EXISTS (
    SELECT FROM issued_spans s WHERE (s.subject,s.item,s.document)=(n.subject,n.item,n.path[1:4])
      AND s.since<=b.ordinal AND (s.until IS NULL OR s.until>=b.ordinal)
      AND n.path[5]<>'k:updatedAt'
  ))
UNION
SELECT p.owner_subject,p.item,e.ordinal FROM webos_teams.project p
JOIN webos_accounting.route r ON (r.business,r.source_project,r.purpose)=(p.business,p.project,'invoice')
JOIN webos_accounting.event e USING(route)
WHERE p.kind='invoicing'
UNION
SELECT owner_subject,item,ordinal FROM webos_invoice.time_delivery;
REVOKE ALL ON webos_invoice.receipt_editions FROM PUBLIC;

-- Only a retired private project with no evidence can reach this removal.
-- Routes with opening decisions or events still protect the project via FKs.
CREATE FUNCTION webos_invoice.release_unused_ledger_binding() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE routes uuid[];
BEGIN
    IF NOT EXISTS (SELECT FROM webos_files.retired_home h WHERE h.subject=OLD.owner_subject) THEN RETURN OLD; END IF;
    SELECT array_agg(r.route) INTO routes FROM webos_accounting.route r
    WHERE (r.business,r.source_project,r.purpose)=(OLD.business,OLD.project,'invoice')
      AND NOT EXISTS(SELECT FROM webos_accounting.source_decision s WHERE s.route=r.route)
      AND NOT EXISTS(SELECT FROM webos_accounting.event e WHERE e.route=r.route);
    DELETE FROM webos_accounting.account_mapping m WHERE m.route=ANY(routes);
    DELETE FROM webos_accounting.route r WHERE r.route=ANY(routes);
    IF NOT EXISTS (SELECT FROM webos_accounting.route r WHERE (r.business,r.source_project)=(OLD.business,OLD.project)) THEN
        DELETE FROM webos_invoice.ledger_origin o WHERE (o.business,o.owner_subject,o.item)=(OLD.business,OLD.owner_subject,OLD.item);
    END IF;
    RETURN OLD;
END;
$$;
REVOKE ALL ON FUNCTION webos_invoice.release_unused_ledger_binding() FROM PUBLIC;
CREATE TRIGGER release_unused_invoice_ledger_binding BEFORE DELETE ON webos_teams.project
FOR EACH ROW WHEN (OLD.kind='invoicing') EXECUTE FUNCTION webos_invoice.release_unused_ledger_binding();

CREATE FUNCTION webos_invoice.purge_unreferenced_editions(who text,file_id uuid,protected bigint[])
RETURNS TABLE(ordinals bigint[],attachments text[],pending boolean)
LANGUAGE plpgsql SET search_path=pg_catalog SET jit=off AS $$
DECLARE previous_bytes text[];
BEGIN
    -- Apply the owning side of the unused route rule even if the invoice
    -- destination is processed before the source timesheet in a sweep.
    DELETE FROM webos_invoice.time_route r
    WHERE (r.owner_subject,r.destination_item)=(who,file_id)
      AND NOT EXISTS(SELECT FROM webos_invoice.time_delivery d WHERE d.route=r.route)
      AND NOT EXISTS(SELECT FROM webos_invoice.routed_time_event e WHERE e.route=r.route);

    SELECT array_agg(r.ordinal ORDER BY r.ordinal) INTO ordinals FROM webos_files.revision r
    WHERE (r.subject,r.id)=(who,file_id) AND NOT r.ordinal=ANY(protected);
    pending:=false;
    IF ordinals IS NULL THEN RETURN NEXT; RETURN; END IF;

    SELECT ARRAY(
        SELECT n.payload FROM webos_invoice.node n WHERE (n.subject,n.item)=(who,file_id) AND n.payload IS NOT NULL
        UNION SELECT f.digest FROM webos_invoice.file_payload f WHERE (f.subject,f.item)=(who,file_id)
    ) INTO previous_bytes;
    PERFORM webos_files.prune_temporal_periods('webos_invoice.node',who,file_id,protected);
    PERFORM webos_files.prune_temporal_periods('webos_invoice.file_payload',who,file_id,protected);
    SELECT array_agg(d.digest) INTO attachments FROM unnest(previous_bytes) d(digest)
    WHERE NOT EXISTS(SELECT FROM webos_invoice.node n WHERE (n.subject,n.item,n.payload)=(who,file_id,d.digest))
      AND NOT EXISTS(SELECT FROM webos_invoice.file_payload f WHERE (f.subject,f.item,f.digest)=(who,file_id,d.digest));
    RETURN NEXT;
END;
$$;

CREATE FUNCTION webos_invoice.purge_private_project(who text,file_id uuid) RETURNS text[]
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF EXISTS(SELECT FROM webos_invoice.receipt_editions d WHERE (d.subject,d.item)=(who,file_id)) THEN
        RAISE EXCEPTION 'Issued billing records must be retained' USING ERRCODE='23503';
    END IF;
    RETURN (SELECT r.attachments FROM webos_invoice.purge_unreferenced_editions(who,file_id,'{}') r);
END;
$$;

REVOKE ALL ON FUNCTION webos_invoice.purge_private_project(text,uuid),
    webos_invoice.purge_unreferenced_editions(text,uuid,bigint[]) FROM PUBLIC;
INSERT INTO webos_files.private_project_cleanup(app,function_schema,function_name,edition_function,receipt_editions,capture_full_project)
VALUES('invoicing','webos_invoice','purge_private_project','purge_unreferenced_editions','webos_invoice.receipt_editions',false);

COMMIT;
