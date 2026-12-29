-- CodeArena coding submissions stored inside the MyLAT MySQL database.
-- Run once against the MyLAT database. MyLAT owns candidate identity and
-- results; the judge service itself is stateless.

CREATE TABLE IF NOT EXISTS coding_submissions (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    candidate_id  BIGINT UNSIGNED NOT NULL,
    problem_slug  VARCHAR(120)    NOT NULL,
    language      VARCHAR(30)     NOT NULL,
    code          MEDIUMTEXT      NOT NULL,
    verdict       VARCHAR(40)     NOT NULL,  -- Accepted / Wrong Answer / Runtime Error / Compile Error / Time Limit Exceeded / Language Unavailable
    passed        INT UNSIGNED    NOT NULL DEFAULT 0,
    total         INT UNSIGNED    NOT NULL DEFAULT 0,
    runtime_ms    INT UNSIGNED    NOT NULL DEFAULT 0,
    created_at    TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_candidate (candidate_id, created_at),
    KEY idx_problem (problem_slug, verdict)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
