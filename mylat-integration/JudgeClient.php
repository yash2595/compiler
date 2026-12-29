<?php
declare(strict_types=1);

/**
 * CodeArena JudgeClient — MyLAT integration.
 *
 * MyLAT (Core PHP 8.2 + MySQL) must never execute candidate code itself.
 * This client calls the CodeArena judge microservice (FastAPI) over HTTP,
 * server-to-server, with an API key. No framework dependencies: cURL only.
 *
 * Usage:
 *   $judge = new JudgeClient('https://judge.example.com', getenv('CODEARENA_API_KEY'));
 *   $result = $judge->submit('sum-of-two', 'python', $candidateCode);
 *   // $result['verdict'], $result['passed'], $result['total'], $result['runtime_ms']
 */
final class JudgeClient
{
    public function __construct(
        private string $baseUrl,
        private string $apiKey = '',
        private int $timeoutSeconds = 30,
    ) {
        $this->baseUrl = rtrim($this->baseUrl, '/');
    }

    /** Judge service health + which language toolchains are available. */
    public function health(): array
    {
        return $this->request('GET', '/api/health');
    }

    /** @return array<int, array{slug:string,title:string,difficulty:string,tags:array}> */
    public function problems(): array
    {
        return $this->request('GET', '/api/problems')['problems'] ?? [];
    }

    /** Full public problem (statement, examples, visible tests). Hidden tests never leave the judge. */
    public function problem(string $slug): array
    {
        return $this->request('GET', '/api/problems/' . rawurlencode($slug))['problem'] ?? [];
    }

    /** Run against visible tests only (practice mode). */
    public function run(string $problemSlug, string $language, string $code): array
    {
        return $this->request('POST', '/api/run', [
            'problem_slug' => $problemSlug,
            'language'     => $language,
            'code'         => $code,
        ]);
    }

    /** Judge against visible + hidden tests (exam mode). Hidden inputs/outputs are not returned. */
    public function submit(string $problemSlug, string $language, string $code): array
    {
        return $this->request('POST', '/api/submit', [
            'problem_slug' => $problemSlug,
            'language'     => $language,
            'code'         => $code,
        ]);
    }

    /** Run code once with custom stdin (playground / scratchpad). */
    public function customRun(string $language, string $code, string $stdin = ''): array
    {
        return $this->request('POST', '/api/custom', [
            'language' => $language,
            'code'     => $code,
            'stdin'    => $stdin,
        ]);
    }

    /**
     * @throws RuntimeException on transport failure or non-2xx judge response.
     */
    private function request(string $method, string $path, ?array $payload = null): array
    {
        $ch = curl_init($this->baseUrl . $path);
        $headers = ['Accept: application/json'];
        if ($this->apiKey !== '') {
            $headers[] = 'X-API-Key: ' . $this->apiKey;
        }

        $options = [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_TIMEOUT        => $this->timeoutSeconds,
            CURLOPT_HTTPHEADER     => $headers,
        ];
        if ($method === 'POST') {
            $options[CURLOPT_POST] = true;
            $options[CURLOPT_POSTFIELDS] = json_encode($payload, JSON_UNESCAPED_UNICODE);
            $headers[] = 'Content-Type: application/json';
            $options[CURLOPT_HTTPHEADER] = $headers;
        }
        curl_setopt_array($ch, $options);

        $body = curl_exec($ch);
        if ($body === false) {
            $error = curl_error($ch);
            curl_close($ch);
            throw new RuntimeException('Judge service unreachable: ' . $error);
        }
        $status = (int) curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
        curl_close($ch);

        $decoded = json_decode((string) $body, true);
        if ($status < 200 || $status >= 300) {
            $detail = is_array($decoded) ? ($decoded['detail'] ?? 'unknown error') : 'unknown error';
            throw new RuntimeException("Judge service error (HTTP {$status}): {$detail}");
        }
        return is_array($decoded) ? $decoded : [];
    }
}
