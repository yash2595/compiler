<?php
declare(strict_types=1);

/**
 * Example: how a MyLAT page would use the CodeArena judge.
 *
 * This is a wiring example, not a drop-in MyLAT page: adapt the session
 * candidate id, PDO connection and HTML to MyLAT's existing layout.
 * The judge URL and API key come from environment/config, never hardcoded
 * secrets in the repo.
 */

require_once __DIR__ . '/JudgeClient.php';

$judge = new JudgeClient(
    getenv('CODEARENA_JUDGE_URL') ?: 'http://127.0.0.1:8000',
    getenv('CODEARENA_API_KEY') ?: ''
);

$result = null;
$error = null;

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $problemSlug = (string) ($_POST['problem_slug'] ?? 'sum-of-two');
    $language    = (string) ($_POST['language'] ?? 'python');
    $code        = (string) ($_POST['code'] ?? '');
    $candidateId = (int) ($_SESSION['candidate_id'] ?? 0); // MyLAT session

    try {
        $result = $judge->submit($problemSlug, $language, $code);

        // Persist in MyLAT MySQL (see schema.sql). $pdo is MyLAT's PDO handle.
        // $stmt = $pdo->prepare(
        //     'INSERT INTO coding_submissions
        //        (candidate_id, problem_slug, language, code, verdict, passed, total, runtime_ms)
        //      VALUES (?, ?, ?, ?, ?, ?, ?, ?)'
        // );
        // $stmt->execute([$candidateId, $problemSlug, $language, $code,
        //                 $result['verdict'], $result['passed'], $result['total'],
        //                 $result['runtime_ms']]);
    } catch (RuntimeException $e) {
        $error = $e->getMessage();
    }
}

$problems = [];
try {
    $problems = $judge->problems();
} catch (RuntimeException $e) {
    $error = $error ?? $e->getMessage();
}
?>
<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Coding Round — MyLAT + CodeArena</title></head>
<body>
  <h1>Coding Round</h1>

  <?php if ($error !== null): ?>
    <p style="color:#b00020"><?= htmlspecialchars($error, ENT_QUOTES, 'UTF-8') ?></p>
  <?php endif; ?>

  <?php if ($result !== null): ?>
    <p>
      Verdict: <strong><?= htmlspecialchars((string) $result['verdict'], ENT_QUOTES, 'UTF-8') ?></strong>
      — <?= (int) $result['passed'] ?>/<?= (int) $result['total'] ?> tests,
      <?= (int) $result['runtime_ms'] ?> ms
    </p>
  <?php endif; ?>

  <form method="post">
    <label>Problem
      <select name="problem_slug">
        <?php foreach ($problems as $p): ?>
          <option value="<?= htmlspecialchars($p['slug'], ENT_QUOTES, 'UTF-8') ?>">
            <?= htmlspecialchars($p['title'] . ' (' . $p['difficulty'] . ')', ENT_QUOTES, 'UTF-8') ?>
          </option>
        <?php endforeach; ?>
      </select>
    </label>
    <label>Language
      <select name="language">
        <option value="python">Python 3</option>
        <option value="javascript">JavaScript (Node)</option>
        <option value="cpp">C++17</option>
        <option value="c">C11</option>
        <option value="java">Java</option>
      </select>
    </label>
    <br>
    <textarea name="code" rows="16" cols="80" spellcheck="false"><?=
        htmlspecialchars((string) ($_POST['code'] ?? ''), ENT_QUOTES, 'UTF-8') ?></textarea>
    <br>
    <button type="submit">Submit</button>
  </form>

  <!-- Alternative: embed the full CodeArena UI in an iframe.
       <iframe src="https://judge.example.com/embed" width="100%" height="800"
               style="border:0"></iframe> -->
</body>
</html>
