-- A group gets its permanent title once, when it reaches three mentions.
ALTER TABLE question_groups RENAME COLUMN question_by_llm TO titled;
