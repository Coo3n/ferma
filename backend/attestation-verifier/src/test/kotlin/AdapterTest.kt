package farm.attestation

import com.android.keyattestation.verifier.*
import com.android.keyattestation.verifier.testing.KeyAttestationCertPathFactory
import com.android.keyattestation.verifier.testing.FakeCalendar
import com.google.gson.JsonObject
import com.google.gson.JsonArray
import com.google.protobuf.ByteString
import java.math.BigInteger
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.cert.TrustAnchor
import java.time.Instant
import java.util.Base64
import kotlin.test.*

class AdapterTest {
  private val key = KeyPairGenerator.getInstance("EC").apply { initialize(256) }.generateKeyPair()
  private val factory = KeyAttestationCertPathFactory()
  private val challenge = ByteArray(32) { 7 }
  private val digest = ByteArray(32) { 9 }
  private val packageName = "dev.farmlab.probe"
  private val now = FakeCalendar.DEFAULT.now()
  private val appId = AttestationApplicationId(setOf(AttestationPackageInfo(packageName, BigInteger.ONE)), setOf(ByteString.copyFrom(digest)))
  private fun description() = KeyDescription(
    attestationVersion=BigInteger.valueOf(3), attestationSecurityLevel=SecurityLevel.TRUSTED_ENVIRONMENT,
    keyMintVersion=BigInteger.valueOf(4), keyMintSecurityLevel=SecurityLevel.TRUSTED_ENVIRONMENT,
    attestationChallenge=ByteString.copyFrom(challenge), uniqueId=ByteString.EMPTY,
    softwareEnforced=AuthorizationList(attestationApplicationId=appId),
    hardwareEnforced=AuthorizationList(origin=Origin.GENERATED, rootOfTrust=RootOfTrust(ByteString.EMPTY, true, VerifiedBootState.VERIFIED, ByteString.EMPTY)))
  private fun request(desc: KeyDescription=description()): JsonObject {
    val chain=factory.generateCertPath(desc, remotelyProvisioned=true, leafKey=key.public).certificatesWithAnchor
    val nonce=Base64.getUrlEncoder().withoutPadding().encodeToString(challenge)
    val payload="{\"session_id\":\"session\",\"challenge\":\"$nonce\"}"
    val envelope=JsonObject().apply {
      addProperty("schema_version",2); addProperty("session_id","session"); addProperty("challenge",nonce); addProperty("payload",payload)
      add("certificate_chain",JsonArray().apply {chain.forEach { add(Base64.getEncoder().encodeToString(it.encoded)) }})
    }
    val signature=Signature.getInstance("SHA256withECDSA").apply {initSign(key.private);update(proofBytes(envelope))}.sign()
    envelope.addProperty("signature",Base64.getEncoder().encodeToString(signature))
    return JsonObject().apply {add("envelope",envelope);addProperty("expected_challenge",nonce);addProperty("expected_package",packageName);addProperty("expected_digest",digest.joinToString(""){"%02x".format(it)})}
  }
  private fun run(req: JsonObject, time: Instant=now, revoked: Set<String> = emptySet()) =
    verifyRequest(req, { setOf(TrustAnchor(factory.root,null)) }, {revoked}, time)
  @Test fun validHardwareProof() { assertEquals("verified",run(request()).status) }
  @Test fun wrongChallenge() {val req=request();req.addProperty("expected_challenge",Base64.getUrlEncoder().withoutPadding().encodeToString(ByteArray(32))); assertEquals("CHALLENGE_MISMATCH",run(req).reason)}
  @Test fun tamperedPayload() {val req=request();req.getAsJsonObject("envelope").addProperty("payload","tampered");assertEquals("PROOF_SIGNATURE_INVALID",run(req).reason)}
  @Test fun wrongApp() {val req=request();req.addProperty("expected_package","other.package");assertEquals("rejected",run(req).status)}
  @Test fun wrongDigest() {val req=request();req.addProperty("expected_digest","00".repeat(32));assertEquals("rejected",run(req).status)}
  @Test fun expiredRkpCertificate() {assertEquals("rejected",run(request(),now.plusSeconds(86400*20)).status)}
  @Test fun futureRkpCertificate() {assertEquals("rejected",run(request(),now.minusSeconds(86400*20)).status)}
  @Test fun revokedCertificate() {assertEquals("rejected",run(request(),revoked=setOf("f00d")).status)}
  @Test fun wrongRoot() {assertEquals("rejected",verifyRequest(request(),GoogleTrustAnchors,{emptySet()},now).status)}
  @Test fun unlockedBoot() {val d=description();assertEquals("BOOT_STATE_UNTRUSTED",run(request(d.copy(hardwareEnforced=d.hardwareEnforced.copy(rootOfTrust=d.hardwareEnforced.rootOfTrust!!.copy(deviceLocked=false))))).reason)}
  @Test fun unverifiedBoot() {val d=description();assertEquals("BOOT_STATE_UNTRUSTED",run(request(d.copy(hardwareEnforced=d.hardwareEnforced.copy(rootOfTrust=d.hardwareEnforced.rootOfTrust!!.copy(verifiedBootState=VerifiedBootState.UNVERIFIED))))).reason)}
  @Test fun softwareKey() {val d=description().copy(attestationSecurityLevel=SecurityLevel.SOFTWARE,keyMintSecurityLevel=SecurityLevel.SOFTWARE);assertEquals("rejected",run(request(d)).status)}
  @Test fun trustNetworkFailure() {assertEquals("unavailable",verifyRequest(request(),{throw java.io.IOException("secret")},{emptySet()},now).status)}
  @Test fun malformedChain() {val req=request();req.getAsJsonObject("envelope").add("certificate_chain",JsonArray().apply {repeat(3){add("AAAA")}});assertEquals("rejected",run(req).status)}
  @Test fun malformedSignature() {val req=request();req.getAsJsonObject("envelope").addProperty("signature","AAAA");assertEquals("PROOF_SIGNATURE_INVALID",run(req).reason)}
  @Test fun publishedTrustCacheLifetime() {assertTrue(trustFresh(now.minusSeconds(50000),50000,86400,now.plusSeconds(36400),now))}
  @Test fun expiredTrustCache() {assertFalse(trustFresh(now.minusSeconds(86401),86401,86400,null,now))}
  @Test fun staleTrustExpiresHeader() {assertFalse(trustFresh(now.minusSeconds(10),10,86400,now.minusSeconds(1),now))}
  @Test fun excessiveTrustMaxAgeIsCapped() {assertFalse(trustFresh(now.minusSeconds(86401),0,604800,null,now))}
  @Test fun futureTrustDate() {assertFalse(trustFresh(now.plusSeconds(301),0,86400,null,now))}
}
