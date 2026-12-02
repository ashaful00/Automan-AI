package com.automan.ai

import android.Manifest
import android.app.AlarmManager
import android.app.PendingIntent
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.util.Base64
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Calendar
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { App() }
    }
}

enum class Screen(val title: String) {
    Chat("Chat"), Create("Create"), Flows("Flows"), Connectors("Connectors"),
    Accounts("Accounts"), Analytics("Analytics"), Browser("Browser"), Settings("Settings")
}

data class ChatMsg(val text: String, val fromUser: Boolean, val bitmap: Bitmap? = null, val copyable: Boolean = false)

fun httpGet(url: String): String {
    val c = URL(url).openConnection() as HttpURLConnection
    c.connectTimeout = 15000; c.readTimeout = 120000
    val code = c.responseCode
    val stream = if (code in 200..299) c.inputStream else c.errorStream
    val text = stream?.bufferedReader()?.readText() ?: ""
    if (code !in 200..299) throw Exception("HTTP $code: $text")
    return text
}

fun httpPostJson(url: String, json: String): String {
    val c = URL(url).openConnection() as HttpURLConnection
    c.requestMethod = "POST"; c.doOutput = true
    c.setRequestProperty("Content-Type", "application/json")
    c.connectTimeout = 15000; c.readTimeout = 300000
    c.outputStream.use { it.write(json.toByteArray()) }
    val code = c.responseCode
    val stream = if (code in 200..299) c.inputStream else c.errorStream
    val text = stream?.bufferedReader()?.readText() ?: ""
    if (code !in 200..299) throw Exception("HTTP $code: $text")
    return text
}

fun jsonEscape(s: String): String = s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n")

fun newSalt(): String {
    val bytes = ByteArray(16)
    SecureRandom().nextBytes(bytes)
    return Base64.encodeToString(bytes, Base64.NO_WRAP)
}

fun hashPassword(password: String, salt: String): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val hashed = digest.digest((salt + ":" + password).toByteArray(Charsets.UTF_8))
    return Base64.encodeToString(hashed, Base64.NO_WRAP)
}

fun summarizeArray(text: String, fields: List<String>): String {
    val arr = JSONArray(text)
    if (arr.length() == 0) return "Nothing here yet."
    val sb = StringBuilder()
    for (i in 0 until minOf(arr.length(), 10)) {
        val o = arr.getJSONObject(i)
        sb.append(fields.map { f -> f + ": " + o.optString(f) }.joinToString(" | ")).append("\n")
    }
    return sb.toString().trim()
}

fun setLocalReminder(context: Context, timeHHMM: String, label: String): String {
    val parts = timeHHMM.split(":")
    val hour = parts.getOrNull(0)?.toIntOrNull() ?: return "Time format HH:MM me do, jaise 18:06."
    val minute = parts.getOrNull(1)?.toIntOrNull() ?: return "Time format HH:MM me do, jaise 18:06."
    if (hour !in 0..23 || minute !in 0..59) return "Time galat hai. HH:MM format use karo."
    val cal = Calendar.getInstance().apply {
        set(Calendar.HOUR_OF_DAY, hour); set(Calendar.MINUTE, minute); set(Calendar.SECOND, 0)
        if (timeInMillis <= System.currentTimeMillis()) add(Calendar.DAY_OF_YEAR, 1)
    }
    val intent = Intent(context, ReminderReceiver::class.java).apply { putExtra("label", label) }
    val pi = PendingIntent.getBroadcast(
        context, (hour * 100 + minute), intent,
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    am.set(AlarmManager.RTC_WAKEUP, cal.timeInMillis, pi)
    return "Reminder set on this phone for " + timeHHMM + " (daily publishing still needs backend + official login)."
}

@Composable
fun Avatar(size: Int = 40) {
    Image(
        painter = painterResource(id = R.drawable.ic_launcher_foreground),
        contentDescription = "AutoMan AI avatar",
        modifier = Modifier.size(size.dp).clip(CircleShape)
    )
}

@Composable
fun SplashScreen(onDone: () -> Unit) {
    val scale = remember { Animatable(0.6f) }
    LaunchedEffect(Unit) {
        scale.animateTo(1.12f, tween(650))
        scale.animateTo(1.0f, tween(350))
        delay(650)
        onDone()
    }
    Box(
        modifier = Modifier.fillMaxSize().background(
            Brush.verticalGradient(listOf(Color(0xFF120024), Color(0xFF3D0066), Color(0xFF001F3F)))
        ),
        contentAlignment = Alignment.Center
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Image(
                painter = painterResource(id = R.drawable.ic_launcher_foreground),
                contentDescription = "AutoMan AI logo",
                modifier = Modifier.size(140.dp).scale(scale.value).clip(CircleShape)
            )
            Text("AutoMan AI", fontSize = 30.sp, color = Color.White, fontWeight = FontWeight.Bold)
            CircularProgressIndicator(color = Color(0xFFFFD600))
            Text("Your automation assistant is getting ready", color = Color.White)
        }
    }
}

@Composable
fun TypingDots() {
    var dots by remember { mutableStateOf(1) }
    LaunchedEffect(Unit) {
        while (true) { delay(350); dots = if (dots >= 3) 1 else dots + 1 }
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Avatar(28)
        Surface(shape = RoundedCornerShape(18.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Text("Thinking" + ".".repeat(dots), modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp), fontSize = 14.sp)
        }
    }
}

@Composable
fun ChatBubble(msg: ChatMsg, onCopy: (String) -> Unit) {
    var visible by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { visible = true }
    AnimatedVisibility(visible = visible, enter = fadeIn(tween(300)) + slideInVertically(tween(300)) { it / 3 }) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
            horizontalArrangement = if (msg.fromUser) Arrangement.End else Arrangement.Start,
            verticalAlignment = Alignment.Top
        ) {
            if (!msg.fromUser) { Avatar(30); Spacer(Modifier.size(8.dp)) }
            Surface(
                shape = RoundedCornerShape(20.dp),
                color = if (msg.fromUser) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant,
                modifier = Modifier.widthIn(max = 300.dp)
            ) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        msg.text, fontSize = 15.sp,
                        color = if (msg.fromUser) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    msg.bitmap?.let {
                        Image(bitmap = it.asImageBitmap(), contentDescription = "Generated image", modifier = Modifier.fillMaxWidth().heightIn(max = 260.dp).clip(RoundedCornerShape(14.dp)))
                    }
                    if (msg.copyable) {
                        OutlinedButton(onClick = { onCopy(msg.text) }) { Text("Copy") }
                    }
                }
            }
        }
    }
}

@Composable
fun InfoCard(title: String, body: String, actionLabel: String? = null, onAction: (() -> Unit)? = null) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 3.dp)
    ) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, fontSize = 16.sp, fontWeight = FontWeight.Bold)
            Text(body, fontSize = 14.sp)
            if (actionLabel != null && onAction != null) OutlinedButton(onClick = onAction) { Text(actionLabel) }
        }
    }
}

@Composable
fun AuthScreen(onSignedIn: (String, String) -> Unit) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("automan", Context.MODE_PRIVATE) }
    var mode by remember { mutableStateOf("welcome") }
    var firstName by remember { mutableStateOf("") }
    var lastName by remember { mutableStateOf("") }
    var email by remember { mutableStateOf(prefs.getString("auth_email", "") ?: "") }
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }

    fun validEmail(value: String): Boolean = value.contains("@") && value.substringAfter("@").contains(".")

    fun signUp() {
        val cleanEmail = email.trim().lowercase(Locale.US)
        val fullName = (firstName.trim() + " " + lastName.trim()).trim()
        when {
            fullName.isEmpty() -> error = "Apna naam likho."
            !validEmail(cleanEmail) -> error = "Sahi email likho."
            password.length < 6 -> error = "Password kam se kam 6 characters ka rakho."
            (prefs.getString("auth_email", "") ?: "").isNotEmpty() -> error = "Is phone par account pehle se hai. Sign in karo."
            else -> {
                val salt = newSalt()
                prefs.edit()
                    .putString("auth_name", fullName)
                    .putString("auth_email", cleanEmail)
                    .putString("auth_salt", salt)
                    .putString("auth_hash", hashPassword(password, salt))
                    .putBoolean("auth_session", true)
                    .putString("profile_name", fullName)
                    .putString("profile_contact", cleanEmail)
                    .apply()
                onSignedIn(fullName, cleanEmail)
            }
        }
    }

    fun signIn() {
        val cleanEmail = email.trim().lowercase(Locale.US)
        val savedEmail = prefs.getString("auth_email", "") ?: ""
        val salt = prefs.getString("auth_salt", "") ?: ""
        val savedHash = prefs.getString("auth_hash", "") ?: ""
        when {
            savedEmail.isEmpty() -> error = "Is phone par account nahi hai. Pehle Sign up karo."
            cleanEmail != savedEmail -> error = "Email is phone ke account se match nahi karta."
            hashPassword(password, salt) != savedHash -> error = "Password galat hai."
            else -> {
                val name = prefs.getString("auth_name", "") ?: ""
                prefs.edit().putBoolean("auth_session", true).putString("profile_name", name).putString("profile_contact", cleanEmail).apply()
                onSignedIn(name, cleanEmail)
            }
        }
    }

    MaterialTheme(colorScheme = darkColorScheme(primary = Color(0xFF8AB4F8), background = Color(0xFF070B1E), surface = Color(0xFF111A3D), onSurface = Color.White, onBackground = Color.White)) {
    Box(
        modifier = Modifier.fillMaxSize().background(
            Brush.verticalGradient(listOf(Color(0xFF070B1E), Color(0xFF111A3D), Color(0xFF05070F)))
        )
    ) {
        Column(
            modifier = Modifier.fillMaxSize().padding(24.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Spacer(Modifier.height(28.dp))
            Avatar(72)
            when (mode) {
                "welcome" -> {
                    Text("AutoMan AI", fontSize = 30.sp, color = Color.White, fontWeight = FontWeight.Bold)
                    Text("AI automation assistant for creators", fontSize = 18.sp, color = Color(0xFFD7DEFF))
                    Spacer(Modifier.height(24.dp))
                    Button(onClick = { mode = "signup"; error = "" }, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("Sign up") }
                    OutlinedButton(onClick = { mode = "signin"; error = "" }, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("I have an account", color = Color.White) }
                    Text("Account is phone par save hota hai. Password plain text me save nahi hota.", color = Color(0xFFB9C2E8), fontSize = 13.sp)
                }
                "signup" -> {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        OutlinedButton(onClick = { mode = "signin"; error = "" }) { Text("Sign in", color = Color.White) }
                    }
                    Text("Sign up in AutoMan AI", fontSize = 26.sp, color = Color.White, fontWeight = FontWeight.Bold)
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        OutlinedTextField(value = firstName, onValueChange = { firstName = it }, modifier = Modifier.weight(1f), label = { Text("First name") }, singleLine = true)
                        OutlinedTextField(value = lastName, onValueChange = { lastName = it }, modifier = Modifier.weight(1f), label = { Text("Last name") }, singleLine = true)
                    }
                    OutlinedTextField(value = email, onValueChange = { email = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Email") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
                    OutlinedTextField(value = password, onValueChange = { password = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Password") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
                    Button(onClick = { signUp() }, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("Continue") }
                }
                else -> {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        OutlinedButton(onClick = { mode = "signup"; error = "" }) { Text("Sign up", color = Color.White) }
                    }
                    Text("Sign in AutoMan AI", fontSize = 26.sp, color = Color.White, fontWeight = FontWeight.Bold)
                    OutlinedTextField(value = email, onValueChange = { email = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Email address") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
                    OutlinedTextField(value = password, onValueChange = { password = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Password") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
                    Button(onClick = { signIn() }, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("Login") }
                    Text("Password reset ke liye backend email setup chahiye; abhi account is phone par local hai.", color = Color(0xFFB9C2E8), fontSize = 13.sp)
                }
            }
            if (error.isNotEmpty()) Text(error, color = Color(0xFFFFB4A2))
        }
    }
    }
}

@Composable
fun App() {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("automan", Context.MODE_PRIVATE) }
    var splash by remember { mutableStateOf(true) }
    var themeName by remember { mutableStateOf(prefs.getString("theme", "Light") ?: "Light") }
    var profileName by remember { mutableStateOf(prefs.getString("profile_name", "") ?: "") }
    var profileContact by remember { mutableStateOf(prefs.getString("profile_contact", "") ?: "") }
    var signedIn by remember { mutableStateOf(prefs.getBoolean("auth_session", false)) }
    var screen by remember { mutableStateOf(Screen.Chat) }
    var backend by remember { mutableStateOf(prefs.getString("backend", "http://10.0.2.2:8765") ?: "http://10.0.2.2:8765") }
    var backendState by remember { mutableStateOf("Backend not checked yet. Direct mode works on this phone.") }
    var voiceOut by remember { mutableStateOf(prefs.getBoolean("voice_out", false)) }
    var input by remember { mutableStateOf("") }
    var thinking by remember { mutableStateOf(false) }
    var topic by remember { mutableStateOf("") }
    var output by remember { mutableStateOf("") }
    var listOut by remember { mutableStateOf("") }
    var bitmap by remember { mutableStateOf<Bitmap?>(null) }
    var browserUrl by remember { mutableStateOf("https://www.facebook.com") }
    var agentPage by remember { mutableStateOf("Ashraf II") }
    var agentPrompt by remember { mutableStateOf(prefs.getString("agent_prompt", "") ?: "") }
    var agentTime by remember { mutableStateOf("18:06") }
    var agentRules by remember { mutableStateOf(prefs.getString("agent_rules", "") ?: "") }
    var platform by remember { mutableStateOf("facebook") }
    var accName by remember { mutableStateOf("") }
    var pubAccId by remember { mutableStateOf("") }
    var pubPath by remember { mutableStateOf("") }
    var pubCaption by remember { mutableStateOf("") }
    var permStatus by remember { mutableStateOf("") }
    val messages = remember { mutableStateListOf<ChatMsg>() }
    val scope = rememberCoroutineScope()
    fun base() = backend.trim().trimEnd('/')

    val tts = remember { TextToSpeech(context, object : TextToSpeech.OnInitListener { override fun onInit(status: Int) {} }) }
    fun speak(text: String) {
        if (!voiceOut) return
        tts.language = Locale.US
        tts.speak(text.take(300), TextToSpeech.QUEUE_FLUSH, null, "automan-voice")
    }
    fun say(text: String, copyable: Boolean = false, bmp: Bitmap? = null) {
        messages.add(ChatMsg(text, fromUser = false, bitmap = bmp, copyable = copyable))
        speak(text)
    }
    fun copyText(text: String) {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("AutoMan", text))
        output = "Copied."
    }

    LaunchedEffect(Unit) {
        if (messages.isEmpty()) {
            val name = if (profileName.isEmpty()) "Creator" else profileName
            messages.add(ChatMsg("Hi " + name + ", main AutoMan AI hoon — tumhara automation assistant. Caption, image, flow ya schedule — bolo kya karna hai. Direct mode is phone par bina backend ke kaam karta hai.", fromUser = false))
        }
    }

    fun directCaption(t: String) {
        thinking = true
        scope.launch {
            try {
                val prompt = URLEncoder.encode("Write a short social media caption with 5 hashtags for: " + t, "UTF-8")
                val r = withContext(Dispatchers.IO) { httpGet("https://text.pollinations.ai/" + prompt) }
                say(r, copyable = true)
            } catch (e: Exception) {
                say("Caption nahi ban paya. Internet check karke phir try karo.")
            } finally { thinking = false }
        }
    }
    fun directImage(t: String) {
        thinking = true
        scope.launch {
            try {
                val prompt = URLEncoder.encode(t, "UTF-8")
                val bmp = withContext(Dispatchers.IO) {
                    URL("https://image.pollinations.ai/prompt/" + prompt + "?width=1080&height=1080&nologo=true").openStream().use { BitmapFactory.decodeStream(it) }
                }
                if (bmp != null) { bitmap = bmp; say("Image ready hai: " + t, bmp = bmp) }
                else say("Image nahi ban payi. Phir try karo.")
            } catch (e: Exception) {
                say("Image nahi ban payi. Internet check karke phir try karo.")
            } finally { thinking = false }
        }
    }
    fun saveRule(page: String, time: String, prompt: String) {
        val rule = page + " | " + time + " | " + prompt
        agentRules = if (agentRules.isEmpty()) rule else agentRules + "\n" + rule
        prefs.edit().putString("agent_rules", agentRules).putString("agent_prompt", prompt).apply()
    }
    fun checkBackend() {
        scope.launch {
            backendState = try {
                val r = withContext(Dispatchers.IO) { httpGet(base() + "/health") }
                "Backend connected: " + r.take(120)
            } catch (e: Exception) { "Backend reachable nahi hai. Direct mode chal raha hai; backend features ke liye sahi address + server chahiye." }
        }
    }

    fun handleSend(raw: String) {
        val text = raw.trim()
        if (text.isEmpty()) return
        messages.add(ChatMsg(text, fromUser = true))
        input = ""
        val low = text.lowercase(Locale.US)
        when {
            low.startsWith("caption") -> {
                val t = text.substringAfter("caption", "").trim().trimStart(':', '-').trim()
                if (t.isEmpty()) { topic = ""; screen = Screen.Create; say("Create screen khol diya — topic likhkar Caption dabao.") }
                else directCaption(t)
            }
            low.startsWith("image") -> {
                val t = text.substringAfter("image", "").trim().trimStart(':', '-').trim()
                if (t.isEmpty()) { screen = Screen.Create; say("Create screen khol diya — topic likhkar Image dabao.") }
                else directImage(t)
            }
            low.contains("schedule") || low.contains("reminder") -> {
                val timeMatch = Regex("""\d{1,2}:\d{2}""").find(text)?.value
                if (timeMatch != null) {
                    saveRule(agentPage, timeMatch, text)
                    say(setLocalReminder(context, timeMatch, text))
                } else { screen = Screen.Flows; say("Flows screen khol diya — page, time aur prompt dekar flow save karo. Phone reminder bhi wahi se set hoga.") }
            }
            low.startsWith("rule") -> {
                val t = text.substringAfter("rule", "").trim().trimStart(':', '-').trim()
                if (t.isEmpty()) say("Rule aise likho: rule: PageName daily history reel")
                else { saveRule(agentPage, agentTime, t); say("Agent rule is phone par save ho gaya: " + t) }
            }
            low.contains("connector") -> { screen = Screen.Connectors; say("Connector Hub khol diya — har connector ka real state wahan dikhega.") }
            low.contains("account") -> { screen = Screen.Accounts; say("Accounts screen khol diya. Publishing ke liye official login + backend OAuth chahiye.") }
            low.contains("analytic") || low.contains("stats") -> { screen = Screen.Analytics; say("Analytics khol diya — backend connect hone par real totals dikhenge.") }
            low.contains("dark") -> { themeName = "Dark"; prefs.edit().putString("theme", "Dark").apply(); say("Dark theme on ho gaya.") }
            low.contains("light") -> { themeName = "Light"; prefs.edit().putString("theme", "Light").apply(); say("Light theme on ho gaya.") }
            low.contains("help") -> say("Main ye kar sakta hoon: caption banana (caption: topic), image banana (image: topic), flow save karna (rule: ...), phone reminder (schedule 18:06), theme badalna (dark/light). Backend connect ho to schedules, accounts aur publishing bhi. Publishing bina official login ke nahi hoga.")
            else -> say("Samajh gaya. Direct mode me main caption/image bana sakta hoon, flow save kar sakta hoon aur reminder set kar sakta hoon. Try karo: caption: " + text.take(40))
        }
    }

    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        permStatus = result.entries.joinToString("\n") { it.key.substringAfterLast('.') + ": " + if (it.value) "Allowed" else "Not allowed" }
    }
    val docLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) say("Attachment select ho gaya: " + uri.toString().take(80) + " — backend connect hone par isse content pipeline me use kar sakte ho.")
    }
    val cameraLauncher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicturePreview()) { bmp ->
        if (bmp != null) { bitmap = bmp; say("Camera photo le liya.", bmp = bmp) } else say("Camera capture cancel ho gaya.")
    }
    val voiceLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: ""
        if (spoken.isNotEmpty()) { input = spoken; handleSend(spoken) }
        else say("Voice samajh nahi aaya. Phir try karo.")
    }

    val scheme = if (themeName == "Dark")
        darkColorScheme(primary = Color(0xFF8AB4F8), background = Color(0xFF101418), surface = Color(0xFF1A2027), surfaceVariant = Color(0xFF232B34))
    else
        lightColorScheme(primary = Color(0xFF5E35B1), background = Color(0xFFF7F7F5), surface = Color.White, surfaceVariant = Color(0xFFECEAF2))

    MaterialTheme(colorScheme = scheme) {
        Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            if (splash) {
                SplashScreen { splash = false }
            } else if (!signedIn) {
                AuthScreen { name, contact ->
                    profileName = name
                    profileContact = contact
                    signedIn = true
                }
            } else {
                Column(modifier = Modifier.fillMaxSize()) {
                    // Header
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Avatar(42)
                        Column(modifier = Modifier.weight(1f)) {
                            Text("AutoMan AI", fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("Direct mode • " + (if (profileName.isEmpty()) "Creator" else profileName), fontSize = 12.sp, color = MaterialTheme.colorScheme.primary)
                        }
                        OutlinedButton(onClick = { screen = Screen.Settings }) { Text("Settings") }
                    }

                    Box(modifier = Modifier.weight(1f)) {
                        when (screen) {
                            Screen.Chat -> {
                                val listState = rememberLazyListState()
                                LaunchedEffect(messages.size, thinking) {
                                    val last = messages.size - 1 + if (thinking) 1 else 0
                                    if (last >= 0) listState.animateScrollToItem(last)
                                }
                                Column(modifier = Modifier.fillMaxSize()) {
                                    LazyColumn(state = listState, modifier = Modifier.weight(1f).padding(horizontal = 14.dp)) {
                                        items(messages) { m -> ChatBubble(m) { copyText(it) } }
                                        if (thinking) item { TypingDots() }
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 6.dp),
                                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                                    ) {
                                        listOf("Create caption", "Create image", "Schedule", "Connectors", "Analytics", "Help").forEach { chip ->
                                            OutlinedButton(onClick = {
                                                when (chip) {
                                                    "Create caption" -> handleSend("caption")
                                                    "Create image" -> handleSend("image")
                                                    "Schedule" -> handleSend("schedule")
                                                    "Connectors" -> handleSend("connectors")
                                                    "Analytics" -> handleSend("analytics")
                                                    else -> handleSend("help")
                                                }
                                            }) { Text(chip) }
                                        }
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(10.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                                    ) {
                                        OutlinedButton(onClick = { docLauncher.launch(arrayOf("image/*", "application/pdf", "text/*")) }) { Text("+") }
                                        OutlinedButton(onClick = { cameraLauncher.launch(null) }) { Text("Camera") }
                                        OutlinedButton(onClick = {
                                            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                                                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                                                putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak your command")
                                            }
                                            voiceLauncher.launch(intent)
                                        }) { Text("Voice") }
                                        OutlinedTextField(
                                            value = input, onValueChange = { input = it },
                                            modifier = Modifier.weight(1f),
                                            placeholder = { Text("Message AutoMan…") }, singleLine = true
                                        )
                                        Button(onClick = { handleSend(input) }) { Text("Send") }
                                    }
                                }
                            }
                            Screen.Create -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Create", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    Text("Direct mode: free keyless caption aur image, bina backend ke.")
                                    OutlinedTextField(value = topic, onValueChange = { topic = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Topic") })
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Button(onClick = {
                                            if (topic.isBlank()) { output = "Pehle topic likho."; return@Button }
                                            output = "Caption ban raha hai..."
                                            scope.launch {
                                                output = try {
                                                    val prompt = URLEncoder.encode("Write a short social media caption with 5 hashtags for: " + topic, "UTF-8")
                                                    withContext(Dispatchers.IO) { httpGet("https://text.pollinations.ai/" + prompt) }
                                                } catch (e: Exception) { "Caption fail. Internet check karo." }
                                            }
                                        }) { Text("Create caption") }
                                        Button(onClick = {
                                            if (topic.isBlank()) { output = "Pehle topic likho."; return@Button }
                                            output = "Image ban rahi hai..."
                                            scope.launch {
                                                try {
                                                    val prompt = URLEncoder.encode(topic, "UTF-8")
                                                    val bmp = withContext(Dispatchers.IO) {
                                                        URL("https://image.pollinations.ai/prompt/" + prompt + "?width=1080&height=1080&nologo=true").openStream().use { BitmapFactory.decodeStream(it) }
                                                    }
                                                    bitmap = bmp
                                                    output = if (bmp != null) "Image ready hai." else "Image fail. Phir try karo."
                                                } catch (e: Exception) { output = "Image fail. Internet check karo." }
                                            }
                                        }) { Text("Create image") }
                                    }
                                    if (output.isNotEmpty()) {
                                        InfoCard("Result", output, "Copy") { copyText(output) }
                                    }
                                    bitmap?.let { Image(bitmap = it.asImageBitmap(), contentDescription = null, modifier = Modifier.fillMaxWidth().heightIn(max = 320.dp).clip(RoundedCornerShape(16.dp))) }
                                }
                            }
                            Screen.Flows -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Flows & Schedule", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    Text("Flow is phone par save hota hai. Phone reminder set ho sakta hai; auto-publish ke liye backend + official login chahiye.")
                                    OutlinedTextField(value = agentPage, onValueChange = { agentPage = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Page or channel name") }, singleLine = true)
                                    OutlinedTextField(value = agentPrompt, onValueChange = { agentPrompt = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Master prompt / rule") })
                                    OutlinedTextField(value = agentTime, onValueChange = { agentTime = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Daily time (HH:MM)") }, singleLine = true)
                                    Button(onClick = {
                                        saveRule(agentPage, agentTime, agentPrompt)
                                        output = "Flow save ho gaya is phone par."
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Save flow on phone") }
                                    Button(onClick = {
                                        output = setLocalReminder(context, agentTime, agentPage + ": " + agentPrompt)
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Set phone reminder") }
                                    Button(onClick = {
                                        scope.launch {
                                            output = try {
                                                withContext(Dispatchers.IO) {
                                                    httpPostJson(base() + "/api/schedules", "{\"account_id\":0,\"time_hhmm\":\"" + jsonEscape(agentTime) + "\",\"timezone\":\"Asia/Kolkata\",\"topic\":\"" + jsonEscape(agentPage + ": " + agentPrompt) + "\"}")
                                                }
                                                "Backend schedule add ho gaya " + agentTime + " par."
                                            } catch (e: Exception) { "Backend schedule fail. Backend connect karo pehle." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Add backend schedule") }
                                    Button(onClick = {
                                        scope.launch {
                                            listOut = try { summarizeArray(withContext(Dispatchers.IO) { httpGet(base() + "/api/schedules") }, listOf("id", "time_hhmm", "topic", "enabled")) }
                                            catch (e: Exception) { "Backend list fail. Backend check karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("View backend schedules") }
                                    if (agentRules.isNotEmpty()) {
                                        Text("Saved flows", fontWeight = FontWeight.Bold)
                                        agentRules.lines().forEach { r -> InfoCard("Flow", r) }
                                        OutlinedButton(onClick = {
                                            agentRules = ""; prefs.edit().remove("agent_rules").apply(); output = "Saved flows clear ho gaye."
                                        }) { Text("Clear saved flows") }
                                    }
                                    if (output.isNotEmpty()) Text(output)
                                    if (listOut.isNotEmpty()) Text(listOut)
                                }
                            }
                            Screen.Connectors -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Connector Hub", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    Text("Har connector ka real state. Jo login/backend maangta hai, wo waisa hi dikhega — fake connected nahi.")
                                    InfoCard("Direct Caption", "Free keyless text tool. State: Ready on phone (internet chahiye).", "Use now") { screen = Screen.Create }
                                    InfoCard("Direct Image", "Free keyless image tool, no-logo request. State: Ready on phone (internet chahiye).", "Use now") { screen = Screen.Create }
                                    InfoCard("Voice Agent", "Android speech input + spoken replies (Settings me voice output on karo). State: Device par depend karta hai.", "Open Chat") { screen = Screen.Chat }
                                    InfoCard("AutoMan Backend", backendState, "Check backend") { checkBackend() }
                                    InfoCard("Facebook", "State: Needs official login + backend OAuth for publishing.", "Open Facebook") { browserUrl = "https://www.facebook.com"; screen = Screen.Browser }
                                    InfoCard("YouTube", "State: Needs official login + backend OAuth for uploads.", "Open YouTube") { browserUrl = "https://www.youtube.com"; screen = Screen.Browser }
                                    InfoCard("Instagram", "State: Needs official login; publishing backend connector se hoga.", "Open Instagram") { browserUrl = "https://www.instagram.com"; screen = Screen.Browser }
                                    Button(onClick = {
                                        scope.launch {
                                            listOut = try { summarizeArray(withContext(Dispatchers.IO) { httpGet(base() + "/api/connectors") }, listOf("id", "name", "provider", "enabled")) }
                                            catch (e: Exception) { "Backend connectors list fail. Backend connect karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("View backend connectors") }
                                    if (listOut.isNotEmpty()) Text(listOut)
                                }
                            }
                            Screen.Accounts -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Accounts", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    Text("Account backend me save hota hai. Publish sirf official OAuth login ke baad hoga — bina login ke fake success nahi milega.")
                                    OutlinedTextField(value = platform, onValueChange = { platform = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Platform (facebook/youtube)") }, singleLine = true)
                                    OutlinedTextField(value = accName, onValueChange = { accName = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Account or page name") }, singleLine = true)
                                    Button(onClick = {
                                        scope.launch {
                                            output = try {
                                                val r = withContext(Dispatchers.IO) { httpPostJson(base() + "/api/accounts", "{\"platform\":\"" + jsonEscape(platform) + "\",\"name\":\"" + jsonEscape(accName) + "\"}") }
                                                "Account backend me save ho gaya. Publishing ke liye official OAuth login chahiye. " + r.take(150)
                                            } catch (e: Exception) { "Account save fail. Backend check karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Add account (backend)") }
                                    Button(onClick = {
                                        scope.launch {
                                            listOut = try { summarizeArray(withContext(Dispatchers.IO) { httpGet(base() + "/api/accounts") }, listOf("id", "platform", "name", "status")) }
                                            catch (e: Exception) { "Account list fail. Backend check karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("View accounts") }
                                    OutlinedTextField(value = pubAccId, onValueChange = { pubAccId = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Publish: account ID") }, singleLine = true)
                                    OutlinedTextField(value = pubPath, onValueChange = { pubPath = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Publish: backend media path") }, singleLine = true)
                                    OutlinedTextField(value = pubCaption, onValueChange = { pubCaption = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Publish: caption") })
                                    Button(onClick = {
                                        scope.launch {
                                            output = try {
                                                val r = withContext(Dispatchers.IO) { httpPostJson(base() + "/api/publish", "{\"account_id\":" + (pubAccId.toIntOrNull() ?: 0) + ",\"path\":\"" + jsonEscape(pubPath) + "\",\"caption\":\"" + jsonEscape(pubCaption) + "\"}") }
                                                "Publish result: " + r.take(300)
                                            } catch (e: Exception) { "Publish fail: " + (e.message ?: "Backend/login check karo.") }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Publish (backend)") }
                                    OutlinedButton(onClick = { browserUrl = "https://www.facebook.com"; screen = Screen.Browser }) { Text("Open Facebook sign-in page") }
                                    OutlinedButton(onClick = { browserUrl = "https://www.youtube.com"; screen = Screen.Browser }) { Text("Open YouTube sign-in page") }
                                    if (output.isNotEmpty()) Text(output)
                                    if (listOut.isNotEmpty()) Text(listOut)
                                }
                            }
                            Screen.Analytics -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Analytics", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    Text(backendState)
                                    OutlinedTextField(value = backend, onValueChange = { backend = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Backend address") }, singleLine = true)
                                    Button(onClick = {
                                        prefs.edit().putString("backend", backend.trim()).apply()
                                        scope.launch {
                                            backendState = try {
                                                val j = JSONObject(withContext(Dispatchers.IO) { httpGet(base() + "/api/stats") })
                                                "Connected accounts: " + j.optInt("connected_accounts") + "\nAI tools: " + j.optInt("connected_ai_tools") + "\nVideos: " + j.optInt("videos_generated") + " | Images: " + j.optInt("images_generated") + "\nScheduled: " + j.optInt("scheduled_posts") + " | Published: " + j.optInt("published_posts") + "\nAutomation: " + if (j.optBoolean("automation_enabled")) "ON" else "OFF"
                                            } catch (e: Exception) { "Backend reachable nahi hai. Address check karo ya Direct mode use karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Save and load analytics") }
                                    Button(onClick = {
                                        scope.launch {
                                            backendState = try { withContext(Dispatchers.IO) { httpPostJson(base() + "/api/automation?on=true", "{}") }; "Master Automation ON ho gaya (backend)." }
                                            catch (e: Exception) { "Automation ON nahi ho paya. Backend check karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Master Automation ON") }
                                    Button(onClick = {
                                        scope.launch {
                                            backendState = try { withContext(Dispatchers.IO) { httpPostJson(base() + "/api/automation?on=false", "{}") }; "Master Automation OFF ho gaya (backend)." }
                                            catch (e: Exception) { "Automation OFF nahi ho paya. Backend check karo." }
                                        }
                                    }, modifier = Modifier.fillMaxWidth()) { Text("Master Automation OFF") }
                                    InfoCard("Phone par saved", "Saved flows: " + if (agentRules.isEmpty()) "0" else agentRules.lines().size.toString() + "\nTheme: " + themeName + "\nVoice output: " + if (voiceOut) "ON" else "OFF")
                                }
                            }
                            Screen.Browser -> {
                                Column(modifier = Modifier.fillMaxSize().padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text("Official pages yahan khulte hain. Sign in sirf official page par karo.", fontSize = 13.sp)
                                    Row(modifier = Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        listOf(
                                            "Facebook" to "https://www.facebook.com",
                                            "Instagram" to "https://www.instagram.com",
                                            "YouTube" to "https://www.youtube.com",
                                            "Meta Business" to "https://business.facebook.com",
                                            "Google" to "https://accounts.google.com"
                                        ).forEach { (label, url) -> OutlinedButton(onClick = { browserUrl = url }) { Text(label) } }
                                    }
                                    AndroidView(
                                        modifier = Modifier.fillMaxSize(),
                                        factory = { ctx ->
                                            WebView(ctx).apply {
                                                webViewClient = WebViewClient()
                                                settings.javaScriptEnabled = true
                                                settings.domStorageEnabled = true
                                                loadUrl(browserUrl)
                                            }
                                        },
                                        update = { view -> if (view.url != browserUrl) view.loadUrl(browserUrl) }
                                    )
                                }
                            }
                            Screen.Settings -> {
                                Column(modifier = Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Text("Settings", fontSize = 22.sp, fontWeight = FontWeight.Bold)
                                    InfoCard("Profile", "Name: " + profileName + "\nContact: " + profileContact + "\nProfile is phone par save hai.")
                                    Text("Theme / Style", fontWeight = FontWeight.Bold)
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        listOf("Light", "Dark").forEach { t ->
                                            if (t == themeName) Button(onClick = {}) { Text(t) }
                                            else OutlinedButton(onClick = { themeName = t; prefs.edit().putString("theme", t).apply() }) { Text(t) }
                                        }
                                    }
                                    Text("Voice output", fontWeight = FontWeight.Bold)
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Button(onClick = { voiceOut = true; prefs.edit().putBoolean("voice_out", true).apply() }) { Text("Voice ON") }
                                        OutlinedButton(onClick = { voiceOut = false; prefs.edit().putBoolean("voice_out", false).apply() }) { Text("Voice OFF") }
                                    }
                                    Text("Permissions", fontWeight = FontWeight.Bold)
                                    Button(onClick = {
                                        permissionLauncher.launch(arrayOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS, Manifest.permission.READ_MEDIA_IMAGES))
                                    }) { Text("Request permissions") }
                                    Button(onClick = {
                                        fun p(name: String, perm: String) = name + ": " + if (ContextCompat.checkSelfPermission(context, perm) == PackageManager.PERMISSION_GRANTED) "Allowed" else "Not allowed"
                                        permStatus = listOf(
                                            p("Camera", Manifest.permission.CAMERA),
                                            p("Microphone", Manifest.permission.RECORD_AUDIO),
                                            p("Notifications", Manifest.permission.POST_NOTIFICATIONS),
                                            p("Photos", Manifest.permission.READ_MEDIA_IMAGES)
                                        ).joinToString("\n")
                                    }) { Text("Check permissions") }
                                    if (permStatus.isNotEmpty()) Text(permStatus)
                                    Button(onClick = {
                                        val intent = Intent(Intent.ACTION_SEND).apply {
                                            type = "text/plain"
                                            putExtra(Intent.EXTRA_TEXT, "AutoMan AI try karo — automation assistant app.")
                                        }
                                        context.startActivity(Intent.createChooser(intent, "Share AutoMan AI"))
                                    }) { Text("Share app") }
                                    Button(onClick = {
                                        val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:automanaihelp@gmail.com"))
                                        context.startActivity(intent)
                                    }) { Text("Help: automanaihelp@gmail.com") }
                                    InfoCard("About AutoMan AI", "AutoMan AI creators ke liye automation assistant hai: captions, images, flows, schedules aur connected accounts. Ye Muse nahi hai; ye tumhara apna AutoMan app hai.\nVersion: 2.0")
                                    Button(onClick = {
                                        prefs.edit().putBoolean("auth_session", false).apply()
                                        signedIn = false
                                    }) { Text("Sign out") }
                                }
                            }
                        }
                    }

                    // Bottom navigation
                    Surface(color = MaterialTheme.colorScheme.surface, shadowElevation = 8.dp) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(8.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            listOf(Screen.Chat, Screen.Create, Screen.Flows, Screen.Connectors, Screen.Analytics).forEach { s ->
                                if (s == screen) Button(onClick = { screen = s }) { Text(s.title) }
                                else OutlinedButton(onClick = { screen = s }) { Text(s.title) }
                            }
                        }
                    }
                }
            }
        }
    }
}
