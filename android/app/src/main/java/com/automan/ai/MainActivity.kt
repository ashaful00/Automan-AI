package com.automan.ai

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.*
import java.net.URL

// Set this to your AutoMan AI backend address (PC/server running uvicorn).
const val BACKEND = "http://10.0.2.2:8765"

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            var stats by remember { mutableStateOf("Loading…") }
            LaunchedEffect(Unit) {
                stats = withContext(Dispatchers.IO) {
                    try { URL("$BACKEND/api/stats").readText() }
                    catch (e: Exception) { "Backend not reachable: ${e.message}" }
                }
            }
            MaterialTheme {
                Column(Modifier.padding(20.dp)) {
                    Text("AutoMan AI", style = MaterialTheme.typography.headlineLarge)
                    Spacer(Modifier.height(12.dp))
                    Card(Modifier.fillMaxWidth()) { Text(stats, Modifier.padding(16.dp)) }
                }
            }
        }
    }
}
