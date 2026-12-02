BEGIN;

-- A time route without approved work or a receipt is private configuration.
-- Release only that route when Time Tracking removes its unused source key.
CREATE FUNCTION webos_invoice.release_unused_time_route() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF starts_with(OLD.native_key,'projects:') THEN
        DELETE FROM webos_invoice.time_route r
        WHERE (r.owner_subject,r.source_item,r.work_project)=(OLD.subject,OLD.item,OLD.native_key)
          AND NOT EXISTS(SELECT FROM webos_invoice.time_delivery d WHERE d.route=r.route)
          AND NOT EXISTS(
              SELECT FROM webos_time.approval_book b JOIN webos_time.work_event e
                ON (e.owner_subject,e.item)=(b.owner_subject,b.item)
              WHERE (b.business,e.owner_subject,e.item,e.project_key,e.currency)=
                    (r.business,r.owner_subject,r.source_item,r.work_project,r.currency)
          );
    END IF;
    RETURN OLD;
END;
$$;
REVOKE ALL ON FUNCTION webos_invoice.release_unused_time_route() FROM PUBLIC;
CREATE TRIGGER release_unused_invoice_time_route
BEFORE DELETE ON webos_time.record_key FOR EACH ROW EXECUTE FUNCTION webos_invoice.release_unused_time_route();

COMMIT;
