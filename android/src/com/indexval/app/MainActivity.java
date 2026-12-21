package com.indexval.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.text.method.PasswordTransformationMethod;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 指数估值 Android 壳应用主界面。
 *
 * 功能：
 *   - 用 WebView 显示 GitHub Pages 上的估值报告（https://shichehu.github.io/indexval/）；
 *   - “刷新”：清缓存重新加载最新页面；
 *   - “立即更新”：调用 GitHub Actions workflow_dispatch 触发云端抓取+生成报告，
 *     轮询运行状态，完成后自动刷新页面（需要在设置里填入有 Actions 写权限的
 *     GitHub Token；Token 只保存在本机 SharedPreferences）；
 *   - “设置”：输入/清除 GitHub Token；
 *   - 每日 06:30 的自动更新由 GitHub Actions 定时任务完成，App 只负责展示。
 *
 * 说明：
 *   - 页面里的站内链接（/indexval/ 下）在 WebView 内打开，站外链接交给系统浏览器；
 *   - 不依赖 AndroidX / Gradle，只用 Android 平台 API，便于用 aapt2 + d8 直接编译。
 */
public class MainActivity extends Activity {

    /** 报告站点地址（GitHub Pages）。 */
    private static final String SITE_URL = "https://shichehu.github.io/indexval/";
    private static final String SITE_HOST = "shichehu.github.io";
    private static final String SITE_PATH_PREFIX = "/indexval";

    /** GitHub 仓库与工作流（手动触发“立即更新”用）。 */
    private static final String REPO = "ShiCheHU/indexval";
    private static final String WORKFLOW = "daily-update.yml";
    private static final String API_BASE = "https://api.github.com/repos/" + REPO;

    private static final String PREFS_NAME = "indexval_prefs";
    private static final String KEY_TOKEN = "github_token";

    private static final String DEFAULT_STATUS = "每日 06:30 自动更新 · 页面可刷新";

    private WebView webView;
    private ProgressBar progressBar;
    private TextView statusText;
    private TextView errorDetail;
    private LinearLayout errorView;
    private ImageButton btnRefresh;
    private ImageButton btnUpdate;
    private ImageButton btnSettings;

    private SharedPreferences prefs;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean updateRunning = new AtomicBoolean(false);
    private boolean pageError = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        webView = findViewById(R.id.webview);
        progressBar = findViewById(R.id.progress_bar);
        statusText = findViewById(R.id.status_text);
        errorDetail = findViewById(R.id.error_detail);
        errorView = findViewById(R.id.error_view);
        btnRefresh = findViewById(R.id.btn_refresh);
        btnUpdate = findViewById(R.id.btn_update);
        btnSettings = findViewById(R.id.btn_settings);

        setupWebView();

        btnRefresh.setOnClickListener(v -> {
            if (updateRunning.get()) {
                toast("云端更新进行中，请稍候…");
                return;
            }
            refreshPage();
        });
        btnUpdate.setOnClickListener(v -> onUpdateClicked());
        btnSettings.setOnClickListener(v -> showTokenDialog(null));
        findViewById(R.id.btn_retry).setOnClickListener(v -> {
            errorView.setVisibility(View.GONE);
            refreshPage();
        });

        loadSite();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setUserAgentString(settings.getUserAgentString() + " IndexValAndroid/1.0");
        webView.setBackgroundColor(Color.parseColor("#F6F7F9"));
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                if (updateRunning.get()) {
                    return;
                }
                if (newProgress >= 100) {
                    progressBar.setVisibility(View.GONE);
                } else {
                    progressBar.setVisibility(View.VISIBLE);
                    progressBar.setIndeterminate(false);
                    progressBar.setProgress(newProgress);
                }
            }
        });

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (isInSite(uri)) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (Exception ignored) {
                    // 没有可用浏览器时忽略，避免崩溃
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                pageError = false;
                if (!updateRunning.get()) {
                    errorView.setVisibility(View.GONE);
                    progressBar.setVisibility(View.VISIBLE);
                    progressBar.setIndeterminate(false);
                    progressBar.setProgress(5);
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!updateRunning.get()) {
                    progressBar.setVisibility(View.GONE);
                    if (!pageError) {
                        statusText.setText(DEFAULT_STATUS);
                    }
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    String description = error.getDescription() == null
                            ? "" : error.getDescription().toString();
                    showPageError(description);
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                            WebResourceResponse errorResponse) {
                if (request.isForMainFrame() && errorResponse.getStatusCode() >= 400) {
                    showPageError("HTTP " + errorResponse.getStatusCode());
                }
            }
        });
    }

    private static boolean isInSite(Uri uri) {
        if (uri == null) {
            return false;
        }
        String host = uri.getHost();
        if (host == null || !host.equalsIgnoreCase(SITE_HOST)) {
            return false;
        }
        String path = uri.getPath();
        return path == null || path.startsWith(SITE_PATH_PREFIX);
    }

    private void loadSite() {
        webView.loadUrl(SITE_URL);
    }

    private void refreshPage() {
        pageError = false;
        errorView.setVisibility(View.GONE);
        statusText.setText("正在刷新页面…");
        // GitHub Pages 默认缓存 10 分钟；清缓存确保拿到更新后的报告
        webView.clearCache(true);
        loadSite();
    }

    private void showPageError(String detail) {
        if (updateRunning.get()) {
            return;
        }
        pageError = true;
        progressBar.setVisibility(View.GONE);
        String text = getString(R.string.error_hint);
        if (detail != null && !detail.isEmpty()) {
            text = text + "\n" + detail;
        }
        errorDetail.setText(text);
        errorView.setVisibility(View.VISIBLE);
    }

    // ---------------------------------------------------------------------
    // 立即更新：调用 GitHub Actions workflow_dispatch 并轮询结果
    // ---------------------------------------------------------------------

    private void onUpdateClicked() {
        if (updateRunning.get()) {
            toast("更新正在进行中…");
            return;
        }
        String token = prefs.getString(KEY_TOKEN, "").trim();
        if (token.isEmpty()) {
            toast("请先设置 GitHub Token");
            showTokenDialog(this::startCloudUpdate);
            return;
        }
        startCloudUpdate();
    }

    private void showTokenDialog(Runnable onSaved) {
        final EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        // 显式设置密码变换：部分系统版本上 setSingleLine 会重置 inputType，导致明文显示
        input.setTransformationMethod(PasswordTransformationMethod.getInstance());
        input.setHint("粘贴 GitHub Token（github_pat_…）");
        String existing = prefs.getString(KEY_TOKEN, "");
        input.setText(existing);

        AlertDialog.Builder builder = new AlertDialog.Builder(this)
                .setTitle("GitHub Token（用于手机触发云端更新）")
                .setMessage("每日 06:30 会自动更新，无需 Token。\n"
                        + "设置 Token 后，点“立即更新”会在手机上触发 GitHub Actions 立即抓取并生成最新报告。\n\n"
                        + "创建方法：GitHub → Settings → Developer settings → "
                        + "Personal access tokens → Fine-grained tokens → Generate new token\n"
                        + "• Repository access：Only select repositories → " + REPO + "\n"
                        + "• Permissions：Actions → Read and write；Contents → Read\n\n"
                        + "Token 只保存在本机，不会上传到其他地方。")
                .setView(input)
                .setPositiveButton("保存", (dialog, which) -> {
                    String value = input.getText().toString().trim();
                    prefs.edit().putString(KEY_TOKEN, value).apply();
                    if (value.isEmpty()) {
                        toast("已清除 Token");
                    } else {
                        toast("Token 已保存");
                        if (onSaved != null) {
                            onSaved.run();
                        }
                    }
                })
                .setNegativeButton("取消", null);
        if (!existing.isEmpty()) {
            builder.setNeutralButton("清除", (dialog, which) -> {
                prefs.edit().remove(KEY_TOKEN).apply();
                toast("已清除 Token");
            });
        }
        builder.show();
    }

    private void startCloudUpdate() {
        if (!updateRunning.compareAndSet(false, true)) {
            return;
        }
        final String token = prefs.getString(KEY_TOKEN, "").trim();
        btnUpdate.setEnabled(false);
        btnRefresh.setEnabled(false);
        errorView.setVisibility(View.GONE);
        progressBar.setIndeterminate(true);
        progressBar.setVisibility(View.VISIBLE);
        statusText.setText("正在触发云端更新…");

        new Thread(() -> {
            try {
                long previousRunId = latestRunId(token);
                dispatchWorkflow(token);
                postStatus("已触发，等待云端任务启动…");

                long runId = -1L;
                long waitDeadline = System.currentTimeMillis() + 180_000L;
                while (System.currentTimeMillis() < waitDeadline) {
                    Thread.sleep(3000L);
                    long latest = latestRunId(token);
                    if (latest > previousRunId) {
                        runId = latest;
                        break;
                    }
                }
                if (runId < 0L) {
                    throw new ApiException("已触发工作流，但未等到新的运行记录；请稍后在 GitHub Actions 查看");
                }

                String lastPhase = "";
                long pollDeadline = System.currentTimeMillis() + 95L * 60_000L;
                while (System.currentTimeMillis() < pollDeadline) {
                    String text = apiRequest("GET", "/actions/runs/" + runId, token, null);
                    JSONObject run = new JSONObject(text);
                    String status = run.optString("status", "");
                    String conclusion = run.optString("conclusion", "");
                    String phase = describeStatus(status);
                    if (!phase.equals(lastPhase)) {
                        lastPhase = phase;
                        postStatus("云端更新：" + phase);
                    }
                    if ("completed".equals(status)) {
                        if ("success".equals(conclusion)) {
                            mainHandler.post(() -> finishUpdate(true, null));
                        } else {
                            String label = conclusion.isEmpty() ? "未知原因" : conclusion;
                            mainHandler.post(() -> finishUpdate(false, "云端任务结束状态：" + label));
                        }
                        return;
                    }
                    Thread.sleep(5000L);
                }
                throw new ApiException("等待云端更新超时；请稍后在 GitHub Actions 查看结果");
            } catch (ApiException exc) {
                mainHandler.post(() -> finishUpdate(false, exc.getMessage()));
            } catch (Exception exc) {
                String raw = exc.getMessage();
                final String message = (raw == null || raw.isEmpty())
                        ? exc.getClass().getSimpleName() : raw;
                mainHandler.post(() -> finishUpdate(false, "网络请求失败：" + message));
            }
        }, "indexval-update").start();
    }

    private static String describeStatus(String status) {
        if ("queued".equals(status) || "waiting".equals(status)
                || "pending".equals(status) || "requested".equals(status)) {
            return "排队中…";
        }
        if ("in_progress".equals(status)) {
            return "运行中（抓取数据 + 生成报告 + 发布）…";
        }
        if ("completed".equals(status)) {
            return "收尾中…";
        }
        return status.isEmpty() ? "未知状态" : status;
    }

    private void postStatus(String text) {
        mainHandler.post(() -> statusText.setText(text));
    }

    private void finishUpdate(boolean success, String detail) {
        updateRunning.set(false);
        btnUpdate.setEnabled(true);
        btnRefresh.setEnabled(true);
        if (success) {
            progressBar.setIndeterminate(false);
            progressBar.setProgress(0);
            progressBar.setVisibility(View.VISIBLE);
            statusText.setText("更新完成，等待页面发布后加载…");
            errorView.setVisibility(View.GONE);
            toast("云端更新完成");
            // gh-pages 推送后 Pages 构建通常需要几秒到几十秒，稍等再加载
            mainHandler.postDelayed(this::reloadAfterUpdate, 8000L);
        } else {
            progressBar.setVisibility(View.GONE);
            statusText.setText(DEFAULT_STATUS);
            new AlertDialog.Builder(this)
                    .setTitle("云端更新未完成")
                    .setMessage((detail == null || detail.isEmpty() ? "" : detail + "\n\n")
                            + "可稍后重试，或在 GitHub → Actions → Daily valuation update 查看日志。")
                    .setPositiveButton("重试", (dialog, which) -> onUpdateClicked())
                    .setNegativeButton("关闭", null)
                    .show();
        }
    }

    private void reloadAfterUpdate() {
        if (webView == null) {
            return;
        }
        statusText.setText("正在加载最新报告…");
        webView.clearCache(true);
        loadSite();
    }

    private long latestRunId(String token) throws Exception {
        String text = apiRequest(
                "GET",
                "/actions/workflows/" + WORKFLOW + "/runs?event=workflow_dispatch&per_page=1",
                token,
                null);
        JSONObject json = new JSONObject(text);
        JSONArray runs = json.optJSONArray("workflow_runs");
        if (runs == null || runs.length() == 0) {
            return 0L;
        }
        return runs.getJSONObject(0).optLong("id", 0L);
    }

    private void dispatchWorkflow(String token) throws Exception {
        apiRequest("POST", "/actions/workflows/" + WORKFLOW + "/dispatches",
                token, "{\"ref\":\"main\"}");
    }

    /**
     * 调用 GitHub REST API。
     *
     * @param method HTTP 方法
     * @param path   以 / 开头的 API 路径（相对仓库 API_BASE）
     * @param token  GitHub Token
     * @param body   JSON 请求体；GET 时为 null
     * @return 响应文本（204 返回空串）
     * @throws Exception 网络错误或非 2xx 响应（ApiException）
     */
    private String apiRequest(String method, String path, String token, String body)
            throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(API_BASE + path).openConnection();
        try {
            conn.setRequestMethod(method);
            conn.setConnectTimeout(15000);
            conn.setReadTimeout(30000);
            conn.setRequestProperty("Authorization", "Bearer " + token);
            conn.setRequestProperty("Accept", "application/vnd.github+json");
            conn.setRequestProperty("X-GitHub-Api-Version", "2022-11-28");
            conn.setRequestProperty("User-Agent", "IndexVal-Android");
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                conn.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream out = conn.getOutputStream()) {
                    out.write(bytes);
                }
            }
            int code = conn.getResponseCode();
            InputStream stream = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            String text = readAll(stream);
            if (code >= 200 && code < 300) {
                return text;
            }
            String message = text;
            try {
                JSONObject json = new JSONObject(text);
                if (json.has("message")) {
                    message = json.getString("message");
                }
            } catch (JSONException ignored) {
                // 非 JSON 错误响应，保留原文
            }
            if (code == 401) {
                throw new ApiException("Token 无效或已过期，请在设置里重新填写");
            }
            if (code == 403) {
                throw new ApiException("Token 权限不足或触发限流：" + message
                        + "\n需要给 Token 授予该仓库 Actions 的读写权限");
            }
            if (code == 404) {
                throw new ApiException("找不到仓库或工作流（请确认 Token 可访问 " + REPO + "，分支为 main）");
            }
            throw new ApiException("GitHub API 返回 " + code + "：" + message);
        } finally {
            conn.disconnect();
        }
    }

    private static String readAll(InputStream stream) throws Exception {
        if (stream == null) {
            return "";
        }
        StringBuilder builder = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            char[] buffer = new char[4096];
            int count;
            while ((count = reader.read(buffer)) != -1) {
                builder.append(buffer, 0, count);
            }
        }
        return builder.toString();
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        mainHandler.removeCallbacksAndMessages(null);
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    /** GitHub API 业务错误（带用户可读提示）。 */
    private static class ApiException extends Exception {
        ApiException(String message) {
            super(message);
        }
    }
}
