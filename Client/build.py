"""Build the release APK with JDK 17 and Android SDK 35, using no remote dependencies."""
import os
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parent.parent
sdk = Path(os.environ['ANDROID_HOME'])
tools = sdk/'build-tools/35.0.0'
platform = sdk/'platforms/android-35/android.jar'
jdk = Path(os.environ['JAVA_HOME'])/'bin'
client = root/'Client'
out = root/'dist'
out.mkdir(exist_ok=True)
apk = out/'AmbientKit-Client.apk'


def run(*args):
    subprocess.run(args, check=True)


with tempfile.TemporaryDirectory(dir=out) as directory:
    work = Path(directory)
    res = work/'res/drawable-nodpi'
    res.mkdir(parents=True)
    shutil.copyfile(root/'AmbientKit_Icon.png', res/'ambientkit_icon.png')
    aapt = tools/'aapt2.exe'
    run(aapt, 'compile', '--dir', work/'res', '-o', work/'res.zip')
    run(aapt, 'link', '-I', platform, '--manifest', client/'AndroidManifest.xml',
        '-o', work/'base.apk', work/'res.zip')
    classes = work/'classes'
    classes.mkdir()
    run(jdk/'javac.exe', '-encoding', 'UTF-8', '-source', '8', '-target', '8',
        '-bootclasspath', str(tools/'core-lambda-stubs.jar') + os.pathsep + str(platform), '-d', classes, *client.glob('*.java'))
    run(jdk/'jar.exe', 'cf', work/'classes.jar', '-C', classes, '.')
    run(jdk/'java.exe', '-cp', tools/'lib/d8.jar', 'com.android.tools.r8.D8',
        '--release', '--min-api', '23', '--lib', platform, '--output', work, work/'classes.jar')
    with zipfile.ZipFile(work/'base.apk', 'a') as package:
        package.write(work/'classes.dex', 'classes.dex')
    run(tools/'zipalign.exe', '-f', '4', work/'base.apk', work/'aligned.apk')
    if sys.argv[1:] == ['--unsigned']:
        shutil.copyfile(work/'aligned.apk', out/'AmbientKit-Client-unsigned.apk')
        sys.exit(0)
    signer = [jdk/'java.exe', '-jar', tools/'lib/apksigner.jar']
    run(*signer, 'sign', '--ks', os.environ['AMBIENTKIT_KEY'], '--ks-type', 'PKCS12',
        '--ks-pass', 'file:'+os.environ['AMBIENTKIT_PASSWORD_FILE'],
        '--v4-signing-enabled', 'false', '--out', work/'signed.apk', work/'aligned.apk')
    run(*signer, 'verify', '--verbose', work/'signed.apk')
    shutil.copyfile(work/'signed.apk', apk)
