<?php

/*
 * Copyright (C) 2026 KSA Technologies, LLC
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */


/*
 * Lab helper (#105): import a CA or a certificate into System > Trust the
 * way the Trust API's import does (CaController "existing", CertController
 * "import"): the PEM is parsed, a key must match its certificate, refid and
 * CA links are set, the config is saved with a backup entry, and the system
 * trust store is rebuilt. Never by editing /conf/config.xml by hand.
 * Run it from /usr/local/opnsense/mvc:
 *
 *   php trust-import.php ca   DESCRIPTION CRT.pem
 *   php trust-import.php cert DESCRIPTION CRT.pem [KEY.pem]
 *   php trust-import.php -d   ca|cert DESCRIPTION        remove it
 *
 * An entry with the same description is replaced in place (same refid), as
 * a renewal would be. Prints the refid. Lab only: not packaged.
 */

use OPNsense\Core\Backend;
use OPNsense\Core\Config;
use OPNsense\Trust\Ca;
use OPNsense\Trust\Cert;

require_once('script/load_phalcon.php');

const USAGE = "usage: php trust-import.php ca|cert DESCRIPTION CRT.pem [KEY.pem] | -d ca|cert DESCRIPTION\n";

$fail = function (string $msg): void {
    fwrite(STDERR, "refused: {$msg}\n");
    exit(1);
};

$args = array_slice($argv, 1);
$delete = ($args[0] ?? '') === '-d';
if ($delete) {
    array_shift($args);
}
[$kind, $descr] = [$args[0] ?? '', $args[1] ?? ''];
if (!in_array($kind, ['ca', 'cert'], true) || $descr === '' || (!$delete && !isset($args[2]))) {
    fwrite(STDERR, USAGE);
    exit(2);
}

$mdl = $kind === 'ca' ? new Ca() : new Cert();
$items = $kind === 'ca' ? $mdl->ca : $mdl->cert;
$node = null;
foreach ($items->iterateItems() as $uuid => $item) {
    if ((string)$item->descr === $descr) {
        $node = $item;
        $found = $uuid;
        break;
    }
}

if ($delete) {
    if ($node === null) {
        echo "not found\n";
        exit(0);
    }
    $items->del($found);
    $mdl->serializeToConfig();
    Config::getInstance()->save(['description' => "os-sbc lab helper trust-import.php: removed {$kind} {$descr}"]);
    (new Backend())->configdRun('system trust configure', true);
    echo "removed\n";
    exit(0);
}

$crt = @file_get_contents($args[2]);
$prv = isset($args[3]) ? @file_get_contents($args[3]) : '';
if ($crt === false || $prv === false) {
    $fail('cannot read the PEM files');
}
if (openssl_x509_parse($crt) === false) {
    $fail('Invalid X509 certificate provided');
}
if ($prv !== '') {
    if (openssl_pkey_get_private($prv) === false) {
        $fail('Invalid private key provided: cannot parse private key data');
    }
    if (openssl_x509_check_private_key($crt, $prv) === false) {
        $fail('Invalid private key provided: private key does not match certificate data');
    }
}
if ($node === null) {
    $node = $items->Add();
}
if (empty((string)$node->refid)) {
    $node->refid = uniqid();
}
$node->descr = $descr;
$node->action = $kind === 'ca' ? 'existing' : 'import';
$node->crt_payload = $crt;
$node->crt = base64_encode($crt);
if ($prv !== '') {
    $node->prv_payload = $prv;
    $node->prv = base64_encode($prv);
}
$messages = $mdl->performValidation();
if (count($messages) > 0) {
    foreach ($messages as $msg) {
        fwrite(STDERR, "refused: " . $msg->getField() . ": " . $msg->getMessage() . "\n");
    }
    exit(1);
}
if ($kind === 'cert') {
    $mdl->linkCaRefs((string)$node->refid);
}
$mdl->serializeToConfig();
Config::getInstance()->save(['description' => "os-sbc lab helper trust-import.php: {$kind} {$descr}"]);
(new Backend())->configdRun('system trust configure', true);
echo (string)$node->refid . "\n";
