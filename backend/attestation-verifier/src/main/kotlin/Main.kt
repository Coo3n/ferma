package farm.attestation

import com.android.keyattestation.verifier.*
import com.android.keyattestation.verifier.challengecheckers.ChallengeMatcher
import com.google.common.collect.ImmutableList
import com.google.gson.Gson
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.google.protobuf.ByteString
import java.io.IOException
import java.math.BigInteger
import java.net.HttpURLConnection
import java.net.URI
import java.security.MessageDigest
import java.security.Signature
import java.security.cert.CertificateFactory
import java.security.cert.TrustAnchor
import java.security.cert.X509Certificate
import java.time.Instant
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Base64

// No raw exception messages or certificate/device-identifying data reach stdout.
data class Row(val id:String,val title:String,val status:String,val value:String,val detail:String="",val method:String="Official Android Key Attestation verifier")
data class Result(val status:String,val reason:String,val checks:List<Row> = emptyList())

fun proofBytes(envelope: JsonObject): ByteArray {
  val payload=envelope.get("payload").asString.toByteArray(Charsets.UTF_8)
  val hash=MessageDigest.getInstance("SHA-256").digest(payload).joinToString(""){"%02x".format(it)}
  return (envelope.get("session_id").asString+"\n"+envelope.get("challenge").asString+"\n"+hash).toByteArray(Charsets.UTF_8)
}

/** Fixed HTTPS Google endpoints, bounded body/time; no stale/offline trust fallback. */
private fun fetchTrust(url:String): ByteArray {
  val connection=URI.create(url).toURL().openConnection() as HttpURLConnection
  try {
    connection.requestMethod="GET"; connection.connectTimeout=3000; connection.readTimeout=5000
    connection.instanceFollowRedirects=false
    connection.setRequestProperty("Cache-Control","no-cache")
    if(connection.responseCode!=200) throw IOException("Trust service unavailable")
    val date=connection.getHeaderField("Date") ?: throw IOException("Trust freshness unknown")
    val age=connection.getHeaderField("Age")?.toLongOrNull() ?: 0L
    val timestamp=ZonedDateTime.parse(date,DateTimeFormatter.RFC_1123_DATE_TIME).toInstant()
    val maxAge=Regex("(?:^|[,\\s])max-age=(\\d+)").find(connection.getHeaderField("Cache-Control") ?: "")?.groupValues?.get(1)?.toLongOrNull() ?: 0L
    val expires=connection.getHeaderField("Expires")?.let { ZonedDateTime.parse(it,DateTimeFormatter.RFC_1123_DATE_TIME).toInstant() }
    if(!trustFresh(timestamp,age,maxAge,expires,Instant.now())) throw IOException("Stale trust response")
    val bytes=connection.inputStream.use { it.readNBytes(1024*1024+1) }
    if(bytes.size>1024*1024) throw IOException("Trust body too large")
    return bytes
  } finally { connection.disconnect() }
}

internal fun trustFresh(date:Instant,age:Long,maxAge:Long,expires:Instant?,now:Instant):Boolean {
  // Respect Google's published cache lifetime, capped at 24h; never extend it.
  val limit=minOf(maxAge,86400L)
  val elapsed=now.epochSecond-date.epochSecond
  return limit>0 && age>=0 && age<limit && elapsed>=-300 && elapsed<limit && (expires==null || now.isBefore(expires))
}

private fun liveRoots():Set<TrustAnchor> {
  val json=JsonParser.parseString(String(fetchTrust("https://android.googleapis.com/attestation/root"),Charsets.UTF_8)).asJsonArray
  if(json.size() !in 1..16) throw IOException("Trust roots invalid")
  return json.map { TrustAnchor(it.asString.asX509Certificate(),null) }.toSet()
}
private fun liveRevocations():Set<String> =
  parseAttestationStatus(fetchTrust("https://android.googleapis.com/attestation/status").inputStream())

/** Injectable trust and time are constructor-level server dependencies, never JSON fields. */
fun verifyRequest(request:JsonObject, roots:()->Set<TrustAnchor>, revoked:()->Set<String>, now:Instant):Result {
  val envelope:JsonObject
  val chain:List<X509Certificate>
  val expectedChallenge:ByteArray
  val appId:AttestationApplicationId
  try {
    envelope=request.getAsJsonObject("envelope")
    require(envelope.get("schema_version").asInt==2)
    expectedChallenge=Base64.getUrlDecoder().decode(request.get("expected_challenge").asString)
    require(expectedChallenge.size==32)
    if(envelope.get("challenge").asString != request.get("expected_challenge").asString) return Result("rejected","CHALLENGE_MISMATCH")
    val digest=request.get("expected_digest").asString
    require(digest.matches(Regex("[a-fA-F0-9]{64}")))
    val app=request.get("expected_package").asString
    require(app.matches(Regex("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)+")))
    appId=AttestationApplicationId(setOf(AttestationPackageInfo(app,BigInteger.ZERO)),setOf(ByteString.copyFrom(digest.chunked(2).map {it.toInt(16).toByte()}.toByteArray())))
    val certificates=envelope.getAsJsonArray("certificate_chain")
    require(certificates.size() in 3..8)
    val factory=CertificateFactory.getInstance("X.509")
    chain=certificates.map {
      val bytes=Base64.getDecoder().decode(it.asString)
      require(bytes.size in 1..32768)
      val input=bytes.inputStream()
      val cert=factory.generateCertificate(input) as X509Certificate
      require(input.available()==0)
      cert
    }
  } catch(e:Exception) { return Result("rejected","ENVELOPE_OR_CHAIN_INVALID") }
  val trustedRoots:Set<TrustAnchor>
  val revokedSerials:Set<String>
  try {trustedRoots=roots();revokedSerials=revoked();require(trustedRoots.isNotEmpty())}
  catch(e:Exception) {return Result("unavailable","TRUST_SERVICE_UNAVAILABLE")}
  val verification=try {
    Verifier({trustedRoots},{revokedSerials},{now},appId,
      ConstraintConfig(attestationApplicationId=AttestationApplicationIdConstraint.STRICT,
        additionalConstraints=ImmutableList.of(SecurityLevelConstraint.MATCHES_CERTIFICATE)))
      .verify(chain,ChallengeMatcher(ByteString.copyFrom(expectedChallenge)))
  } catch(e:Exception) {return Result("unavailable","VERIFIER_INTERNAL_ERROR")}
  when(verification) {
    is VerificationResult.Success -> {
      if(verification.securityLevel==SecurityLevel.SOFTWARE) return Result("rejected","SOFTWARE_ATTESTATION")
      if(!verification.deviceLocked || verification.verifiedBootState!=VerifiedBootState.VERIFIED) return Result("rejected","BOOT_STATE_UNTRUSTED")
      // Key comes from the authenticated path result, never an uploaded public-key field.
      val proofValid=try {
        val signature=Base64.getDecoder().decode(envelope.get("signature").asString)
        signature.size in 8..144 && Signature.getInstance("SHA256withECDSA").run {
          initVerify(verification.publicKey);update(proofBytes(envelope));verify(signature)
        }
      } catch(e:Exception) {false}
      if(!proofValid) return Result("rejected","PROOF_SIGNATURE_INVALID")
      return Result("verified","HARDWARE_ATTESTATION_VERIFIED",listOf(
        Row("keystore_chain","Цепочка сертификатов","observed","Проверены доверенный корень, отзыв и допустимые сроки"),
        Row("keystore_challenge","Сессионный challenge","observed","Совпадает с challenge сервера"),
        Row("keystore_app","Приложение и подпись APK","observed","Проверены по аттестации"),
        Row("keystore_hardware","Защита ключа","observed",verification.securityLevel.name),
        Row("keystore_boot","Verified Boot","observed","VERIFIED; загрузчик заблокирован"),
        Row("keystore_proof","Подпись отчёта","observed","Проверена аттестованным ключом")))
    }
    is VerificationResult.ChallengeMismatch -> return Result("rejected","CHALLENGE_MISMATCH")
    is VerificationResult.PathValidationFailure -> return Result("rejected","CHAIN_INVALID")
    is VerificationResult.ChainParsingFailure -> return Result("rejected","CHAIN_INVALID")
    is VerificationResult.ExtensionParsingFailure -> return Result("rejected","EXTENSION_INVALID")
    is VerificationResult.ConstraintViolation -> return Result("rejected","ATTESTATION_CONSTRAINT_VIOLATION")
    is VerificationResult.SoftwareAttestationUnsupported -> return Result("rejected","SOFTWARE_ATTESTATION")
  }
}

fun main() {
  val result=try {
    val input=System.`in`.readNBytes(600*1024+1)
    if(input.size>600*1024) Result("rejected","ENVELOPE_TOO_LARGE")
    else verifyRequest(JsonParser.parseString(String(input,Charsets.UTF_8)).asJsonObject,::liveRoots,::liveRevocations,Instant.now())
  } catch(e:Exception) {Result("rejected","ENVELOPE_INVALID")}
  println(Gson().toJson(result))
}
