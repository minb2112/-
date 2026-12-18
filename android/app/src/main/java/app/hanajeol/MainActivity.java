package app.hanajeol;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** 배포된 하나절 주소를 앱 화면으로 보여 줍니다. */
public class MainActivity extends Activity {

    private static final String HOME_HOST = "hanajeol.vercel.app";
    private static final String HOME_URL = "https://" + HOME_HOST + "/";

    private static final String OFFLINE_PAGE =
        "<!doctype html><html lang='ko'><head><meta charset='utf-8'>"
        + "<meta name='viewport' content='width=device-width,initial-scale=1'></head>"
        + "<body style='margin:0;font-family:sans-serif;background:#FBF3E4;color:#4A3322;"
        + "display:flex;align-items:center;justify-content:center;height:100vh;text-align:center'>"
        + "<div><h2>인터넷에 연결되지 않았어요</h2>"
        + "<p>연결을 확인한 뒤 다시 시도해 주세요.</p>"
        + "<p><a href='" + HOME_URL + "' style='display:inline-block;padding:10px 22px;"
        + "border-radius:999px;background:#4A3322;color:#fff;text-decoration:none'>다시 시도</a></p>"
        + "</div></body></html>";

    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#FBF3E4"));
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        // 예약 기록(브라우저 저장소)이 앱을 껐다 켜도 남도록 함
        s.setDomStorageEnabled(true);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (HOME_HOST.equals(uri.getHost())) {
                    return false; // 하나절 페이지는 앱 안에서 열기
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri)); // 다른 사이트는 브라우저로
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    view.loadDataWithBaseURL(HOME_URL, OFFLINE_PAGE, "text/html", "utf-8", null);
                }
            }
        });

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState);
        } else {
            web.loadUrl(HOME_URL);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        web.saveState(outState);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack(); // 뒤로 가기 버튼은 이전 페이지로
        } else {
            super.onBackPressed();
        }
    }
}
