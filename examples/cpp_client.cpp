#include <curl/curl.h>
#include <cstdlib>
#include <iostream>
#include <string>

int main() {
    const char* token = std::getenv("DEMIURGE_PROXY_KEY");
    if (!token || !*token) {
        std::cerr << "Define DEMIURGE_PROXY_KEY antes de ejecutar este ejemplo.\n";
        return 1;
    }
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return 1;
    CURL* request = curl_easy_init();
    if (!request) {
        curl_global_cleanup();
        return 1;
    }
    const std::string auth = "Authorization: Bearer " + std::string(token);
    curl_slist* headers = curl_slist_append(nullptr, "Content-Type: application/json");
    curl_slist* with_auth = headers ? curl_slist_append(headers, auth.c_str()) : nullptr;
    if (!with_auth) {
        curl_slist_free_all(headers);
        curl_easy_cleanup(request);
        curl_global_cleanup();
        return 1;
    }
    const char* body = R"({"model":"demiurge/auto","messages":[{"role":"user","content":"Explain API keys in one sentence."}],"max_completion_tokens":256})";
    curl_easy_setopt(request, CURLOPT_URL, "http://127.0.0.1:8787/v1/chat/completions");
    curl_easy_setopt(request, CURLOPT_HTTPHEADER, with_auth);
    curl_easy_setopt(request, CURLOPT_POSTFIELDS, body);
    curl_easy_setopt(request, CURLOPT_NOPROXY, "*");
    curl_easy_setopt(request, CURLOPT_TIMEOUT, 70L);
    const CURLcode result = curl_easy_perform(request);
    long status = 0;
    curl_easy_getinfo(request, CURLINFO_RESPONSE_CODE, &status);
    curl_slist_free_all(with_auth);
    curl_easy_cleanup(request);
    curl_global_cleanup();
    if (result != CURLE_OK) std::cerr << curl_easy_strerror(result) << '\n';
    return result == CURLE_OK && status >= 200 && status < 300 ? 0 : 1;
}
