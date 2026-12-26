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
 * Lab helper (#137): change os-sbc settings through the model, the way the
 * GUI's Save and Apply do, never by editing /conf/config.xml by hand.
 * Copy it to the lab firewall and run it from /usr/local/opnsense/mvc:
 *
 *   php sbc-set.php [-n] section.field=value [section.field=value ...]
 *   php sbc-set.php -g section.field [...]       print current values
 *
 * Every value is set on the OPNsense\SBC\SBC model and validated by it; on
 * any validation message nothing is saved. A save makes a normal config
 * backup entry. Then, unless -n, it applies like Services > SBC > Apply
 * (ApiMutableServiceControllerBase::reconfigureAction): filter reload,
 * template reload OPNsense/SBC, sbc reload (or start). An empty value
 * (security.phone_networks=) clears a field. Lab only: not packaged.
 */

use OPNsense\Core\Backend;
use OPNsense\Core\Config;
use OPNsense\SBC\SBC;

require_once('script/load_phalcon.php');

const USAGE = "usage: php sbc-set.php [-n] section.field=value ... | -g section.field ...\n";

$apply = true;
$get = false;
$pairs = [];
foreach (array_slice($argv, 1) as $arg) {
    if ($arg === '-n') {
        $apply = false;
    } elseif ($arg === '-g') {
        $get = true;
    } elseif ($get) {
        $pairs[$arg] = null;
    } elseif (strpos($arg, '=') !== false) {
        [$path, $value] = explode('=', $arg, 2);
        $pairs[$path] = $value;
    } else {
        fwrite(STDERR, USAGE);
        exit(2);
    }
}
if (empty($pairs)) {
    fwrite(STDERR, USAGE);
    exit(2);
}

$mdl = new SBC();
foreach ($pairs as $path => $value) {
    $node = $mdl->getNodeByReference($path);
    if ($node === null || $node->isContainer()) {
        fwrite(STDERR, "no such setting: {$path}\n");
        exit(2);
    }
    if ($get) {
        echo "{$path}=" . $node->getValue() . "\n";
    } else {
        echo "{$path}: '" . $node->getValue() . "' -> '{$value}'\n";
        $node->setValue($value);
    }
}
if ($get) {
    exit(0);
}

$messages = $mdl->performValidation();
if (count($messages) > 0) {
    foreach ($messages as $msg) {
        fwrite(STDERR, "refused: " . $msg->getField() . ": " . $msg->getMessage() . "\n");
    }
    exit(1);
}
$mdl->serializeToConfig();
Config::getInstance()->save(['description' => 'os-sbc lab helper sbc-set.php: ' . implode(' ', array_keys($pairs))]);
echo "saved\n";

if (!$apply) {
    exit(0);
}
$backend = new Backend();
$backend->configdRun('filter reload skip_alias');
$template = trim($backend->configdpRun('template reload', ['OPNsense/SBC']));
if ($template !== 'OK') {
    fwrite(STDERR, "template reload failed: {$template}\n");
    exit(1);
}
if ((string)$mdl->general->enabled === '1') {
    $running = strpos($backend->configdRun('sbc status'), 'is running') !== false;
    $action = $running ? 'reload' : 'start';
    $result = trim($backend->configdRun('sbc ' . $action));
    echo "applied: sbc {$action}: {$result}\n";
} else {
    echo "applied: SBC disabled, not started\n";
}
