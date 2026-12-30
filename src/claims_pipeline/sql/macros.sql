-- Typed parsing of the all-text raw layer. Anything unparseable becomes NULL,
-- and the `parse_*` quality checks count non-blank inputs that were lost.
CREATE OR REPLACE MACRO clean(s) AS nullif(trim(s), '');
CREATE OR REPLACE MACRO ymd(s) AS CAST(try_strptime(clean(s), '%Y%m%d') AS DATE);
CREATE OR REPLACE MACRO amount(s) AS TRY_CAST(clean(s) AS DECIMAL(12, 2));
CREATE OR REPLACE MACRO quantity(s) AS TRY_CAST(clean(s) AS DECIMAL(12, 3));
CREATE OR REPLACE MACRO whole(s) AS TRY_CAST(clean(s) AS INTEGER);
CREATE OR REPLACE MACRO flag(s) AS CASE clean(s) WHEN '1' THEN TRUE WHEN '2' THEN FALSE END;
-- Unique non-blank values, first appearance first.
CREATE OR REPLACE MACRO distinct_in_order(l) AS
    list_filter([clean(v) FOR v IN l], lambda x, i: x IS NOT NULL AND list_position([clean(v) FOR v IN l], x) = i);
