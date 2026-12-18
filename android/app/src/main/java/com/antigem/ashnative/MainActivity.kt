package com.antigem.ashnative

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.util.Locale

/**
 * Native Android shell for ASH: hosts the local Liquid Glass web UI in a
 * WebView and adds the two things the browser cannot do as well on Android:
 * native speech recognition and native text-to-speech.
 */
class MainActivity : Activity(), RecognitionListener {

    private lateinit var webView: WebView
    private var recognizer: SpeechRecognizer? = null
    private var micConsentPending = false
    private var tts: TextToSpeech? = null
    private var ttsReady = false

    private val ashUrl = "http://127.0.0.1:8765/"

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        webView = WebView(this)
        setContentView(webView)

        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.settings.allowFileAccess = false
        webView.settings.allowContentAccess = false

        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                val wantsMic = request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                if (wantsMic && checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                        == PackageManager.PERMISSION_GRANTED) {
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    request.deny()
                }
            }
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, url: String): Boolean {
                return if (isLoopback(url)) {
                    false
                } else {
                    // Never open arbitrary links inside the trusted local shell.
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    true
                }
            }

            override fun shouldInterceptRequest(
                view: WebView,
                request: WebResourceRequest,
            ): WebResourceResponse? {
                // Defense in depth: even a compromised page cannot pull
                // non-loopback content (iframes, scripts, beacons) into the
                // WebView that owns the ASHNative bridge.
                val url = request.url
                val scheme = url.scheme ?: ""
                if ((scheme == "http" || scheme == "https") && !isLoopback(url.toString())) {
                    return WebResourceResponse(
                        "text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)),
                    )
                }
                return null
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: WebResourceError,
            ) {
                if (request.isForMainFrame) {
                    view.loadUrl("file:///android_asset/offline.html")
                }
            }
        }

        webView.addJavascriptInterface(Bridge(), "ASHNative")
        webView.loadUrl(ashUrl)

        recognizer = SpeechRecognizer.createSpeechRecognizer(this).also {
            it.setRecognitionListener(this)
        }
        tts = TextToSpeech(this) { status ->
            ttsReady = status == TextToSpeech.SUCCESS
            if (ttsReady) tts?.language = Locale.getDefault()
        }
    }

    override fun onPause() {
        webView.onPause()
        tts?.stop()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        webView.saveState(outState)
    }

    override fun onRestoreInstanceState(savedInstanceState: Bundle) {
        super.onRestoreInstanceState(savedInstanceState)
        webView.restoreState(savedInstanceState)
    }

    override fun onDestroy() {
        recognizer?.destroy()
        tts?.shutdown()
        webView.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Android, still required on API 24 devices.")
    override fun onBackPressed() {
        if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
    }

    // ---------- Native bridge exposed to the ASH web UI ----------
    inner class Bridge {
        private fun trusted(): Boolean {
            val url = webView.url ?: return false
            if (!isLoopback(url)) return false
            return Uri.parse(url).port == 8765
        }

        @JavascriptInterface
        fun platform(): String = if (trusted()) "android" else ""

        @JavascriptInterface
        fun startVoiceInput(): Boolean {
            if (!trusted()) return false
            return runOnUiThreadToMain { startListening() }
        }

        @JavascriptInterface
        fun speak(text: String) {
            if (!trusted()) return
            runOnUiThread {
                if (ttsReady && text.isNotBlank()) {
                    tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "ash-reply")
                }
            }
        }

        @JavascriptInterface
        fun stopSpeaking() {
            if (!trusted()) return
            runOnUiThread { tts?.stop() }
        }

        @JavascriptInterface
        fun reloadAsh() {
            if (!trusted()) return
            runOnUiThread { webView.loadUrl(ashUrl) }
        }

        @JavascriptInterface
        fun openCheckout(url: String): Boolean {
            if (!trusted() || !isLoopback(url)) return false
            // runOnUiThread posts when called from the JavaBridge thread; the
            // enqueue succeeded, so report truthfully without blocking on a
            // result that has not been produced yet.
            runOnUiThread {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (error: ActivityNotFoundException) {
                    webView.evaluateJavascript(
                        "window.ashNativeVoiceError && window.ashNativeVoiceError('checkout')",
                        null,
                    )
                } catch (error: SecurityException) {
                    webView.evaluateJavascript(
                        "window.ashNativeVoiceError && window.ashNativeVoiceError('checkout')",
                        null,
                    )
                }
            }
            return true
        }
    }

    private fun <T> runOnUiThreadToMain(block: () -> T): T {
        if (Thread.currentThread().name == "main") return block()
        var result: T? = null
        val latch = java.util.concurrent.CountDownLatch(1)
        runOnUiThread { result = block(); latch.countDown() }
        latch.await()
        @Suppress("UNCHECKED_CAST")
        return result as T
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != MIC_REQUEST) return
        val granted = grantResults.isNotEmpty() &&
            grantResults[0] == PackageManager.PERMISSION_GRANTED
        if (micConsentPending) {
            micConsentPending = false
            if (granted) {
                // The first voice tap asked for permission; start listening now
                // instead of forcing a second tap.
                startListening()
            } else {
                Toast.makeText(this, "Microphone permission denied.", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun startListening(): Boolean {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            micConsentPending = true
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), MIC_REQUEST)
            return false
        }
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toLanguageTag())
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        }
        val activeRecognizer = recognizer ?: return false
        return try {
            activeRecognizer.startListening(intent)
            true
        } catch (error: SecurityException) {
            Toast.makeText(this, "Microphone permission is required.", Toast.LENGTH_SHORT).show()
            false
        }
    }

    private fun sendVoiceResult(text: String, isFinal: Boolean) {
        val quoted = JSONObject.quote(text)
        runOnUiThread {
            webView.evaluateJavascript(
                "window.ashNativeVoiceResult && window.ashNativeVoiceResult($quoted, $isFinal)",
                null,
            )
        }
    }

    // ---------- SpeechRecognitionListener ----------
    override fun onReadyForSpeech(params: Bundle?) {}
    override fun onBeginningOfSpeech() {}
    override fun onRmsChanged(rmsdB: Float) {}
    override fun onBufferReceived(buffer: ByteArray?) {}
    override fun onEndOfSpeech() {}
    override fun onEvent(eventType: Int, params: Bundle?) {}

    override fun onError(error: Int) {
        val message = when (error) {
            SpeechRecognizer.ERROR_NO_MATCH -> "I didn't catch that."
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission is required."
            SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
                "Speech recognition needs a network or offline language pack."
            else -> "Voice input failed."
        }
        runOnUiThread {
            Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
            webView.evaluateJavascript(
                "window.ashNativeVoiceError && window.ashNativeVoiceError($error)",
                null,
            )
        }
    }

    override fun onPartialResults(partialResults: Bundle?) {
        val text = partialResults
            ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
            ?.firstOrNull() ?: return
        sendVoiceResult(text, false)
    }

    override fun onResults(results: Bundle?) {
        val text = results
            ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
            ?.firstOrNull()
        if (text.isNullOrBlank()) {
            runOnUiThread {
                webView.evaluateJavascript(
                    "window.ashNativeVoiceError && window.ashNativeVoiceError(-1)", null,
                )
            }
            return
        }
        sendVoiceResult(text, true)
    }

    companion object {
        private const val MIC_REQUEST = 7
        private val LOOPBACK_HOSTS = setOf("127.0.0.1", "localhost", "::1", "[::1]")

        private fun isLoopback(url: String): Boolean {
            if (url.startsWith("file:///android_asset/")) return true
            val parsed = Uri.parse(url)
            val scheme = parsed.scheme ?: return false
            return (scheme == "http" || scheme == "https") &&
                LOOPBACK_HOSTS.contains(parsed.host)
        }
    }
}
