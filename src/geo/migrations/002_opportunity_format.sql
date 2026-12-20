-- The format that suits each opportunity, so drafting can offer a mix of FAQ, blog and comparison.
ALTER TABLE opportunities
    ADD COLUMN best_format text NOT NULL DEFAULT 'faq' CHECK (best_format IN ('faq', 'blog', 'comparison'));
