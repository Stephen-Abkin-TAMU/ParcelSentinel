import test from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPair, SignJWT } from 'jose';
import { authRoute, session, issueSession, verifyGoogleCredential, ALLOWED_EMAIL } from '../src/auth.js';
import worker from '../src/index.js';
const origin='https://parcel.example';
const env={SESSION_SECRET:'local-test-secret-'.repeat(4), GOOGLE_CLIENT_ID:'123-test.apps.googleusercontent.com', ASSETS:{fetch:async()=>new Response('private asset')}};
const {publicKey,privateKey}=await generateKeyPair('RS256');
async function token(claims={},key=privateKey) {
  return new SignJWT({email:ALLOWED_EMAIL,email_verified:true,nonce:'expected-nonce',...claims}).setProtectedHeader({alg:'RS256'}).setIssuer(claims.iss || 'https://accounts.google.com').setAudience(claims.aud || env.GOOGLE_CLIENT_ID).setSubject('google-user').setIssuedAt().setExpirationTime(claims.exp || '5m').sign(key);
}
test('Google signatures, exact account, verified email, audience, issuer, expiry and nonce are enforced',async()=>{
  const verify=async claims=>verifyGoogleCredential(await token(claims),env.GOOGLE_CLIENT_ID,'expected-nonce',publicKey);
  assert.equal((await verify({})).email,ALLOWED_EMAIL);
  for(const claims of [{email:'someone@gmail.com'},{email:'csce483gate+other@gmail.com'},{email_verified:false},{email_verified:'true'},{aud:'another-client'},{azp:'another-client'},{iss:'https://evil.example'},{exp:1},{nonce:'wrong'}]) await assert.rejects(verify(claims));
  const other=await generateKeyPair('RS256');
  await assert.rejects(verifyGoogleCredential(await token({},other.privateKey),env.GOOGLE_CLIENT_ID,'expected-nonce',publicKey));
});
test('website sessions are signed, expiring, origin-bound and restricted to the allowed account',async()=>{
  const header=await issueSession({email:ALLOWED_EMAIL,sub:'google-user'},env,origin);
  assert.match(header,/Path=\/; Max-Age=604800; HttpOnly; Secure; SameSite=Lax/);
  const cookie=header.split(';')[0];
  assert.equal((await session(new Request(origin,{headers:{Cookie:cookie}}),env)).email,ALLOWED_EMAIL);
  for(const bad of [cookie+'bad','parcel_camera=old-workspace-token','parcel-demo-session=user1']) assert.equal(await session(new Request(origin,{headers:{Cookie:bad}}),env),null);
  assert.equal(await session(new Request('https://preview.example',{headers:{Cookie:cookie}}),env),null);
  assert.equal(await session(new Request(origin,{headers:{Cookie:cookie}}),{...env,SESSION_SECRET:'rotated-secret-'.repeat(4)}),null);
  await assert.rejects(issueSession({email:'someone@gmail.com',sub:'wrong'},env,origin));
  const expired=await new SignJWT({email:ALLOWED_EMAIL,sub:'google-user',purpose:'session'}).setProtectedHeader({alg:'HS256'}).setIssuer(origin).setAudience('parcelsentinel').setIssuedAt(1).setExpirationTime(2).sign(new TextEncoder().encode(env.SESSION_SECRET));
  assert.equal(await session(new Request(origin,{headers:{Cookie:'__Host-parcel_session='+expired}}),env),null);
});
test('sign-in fails closed without configuration, a challenge, same origin, or a valid Google credential',async()=>{
  assert.equal((await authRoute(new Request(origin+'/api/auth/config'),{})).status,503);
  const config=await authRoute(new Request(origin+'/api/auth/config'),env); const body=await config.json();
  assert.ok(body.nonce); assert.equal(body.clientId,env.GOOGLE_CLIENT_ID); assert.ok(!JSON.stringify(body).includes(env.SESSION_SECRET));
  const cookie=config.headers.get('Set-Cookie').split(';')[0];
  for(const [headers,status] of [[{Origin:'https://evil.example',Cookie:cookie},403],[{Origin:origin},401],[{Origin:origin,Cookie:cookie},401]]) {
    assert.equal((await authRoute(new Request(origin+'/api/auth/google',{method:'POST',headers,body:JSON.stringify({credential:'fake'})}),env)).status,status);
  }
  assert.equal((await authRoute(new Request(origin+'/api/auth/logout',{method:'POST',headers:{Origin:'https://evil.example'}}),env)).status,403);
  const logout=await authRoute(new Request(origin+'/api/auth/logout',{method:'POST',headers:{Origin:origin}}),env);
  assert.equal(logout.status,204); assert.match(logout.headers.get('Set-Cookie'),/Max-Age=0/);
});
test('sample walkthrough and assets require the same Google session; old live URL redirects to main',async()=>{
  const cookie=(await issueSession({email:ALLOWED_EMAIL,sub:'google-user'},env,origin)).split(';')[0];
  for(const path of ['/demo/','/demo/index.html','/app.js','/demo-data.js','/styles.css','/assets/private-video.mp4']) {
    const denied=await worker.fetch(new Request(origin+path),env); assert.equal(denied.status,302); assert.equal(denied.headers.get('Location'),'/');
    const allowed=await worker.fetch(new Request(origin+path,{headers:{Cookie:cookie}}),env); assert.equal(allowed.status,200); assert.equal(allowed.headers.get('Cache-Control'),'private, no-store');
  }
  assert.equal((await worker.fetch(new Request(origin),env)).status,200);
  assert.equal((await worker.fetch(new Request(origin+'/assets/parcel-shield.png'),env)).status,200);
  for (const path of ['/live', '/live/', '/live/index.html']) {
    const response = await worker.fetch(new Request(origin + path), env);
    assert.equal(response.status, 302);
    assert.equal(response.headers.get('Location'), '/');
  }
  assert.equal((await worker.fetch(new Request(origin+'/api/secret-check'),env)).status,401);
});
