-- A question that names another brand's product is answered as a brand-free page about the product type or
-- ingredient. This is the question that page answers; NULL means the page answers the group's own question.
ALTER TABLE opportunities ADD COLUMN page_question text;
ALTER TABLE drafts ADD COLUMN question text;
