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
 * Lab helper (#105): add, change or remove an os-sbc trunk through the
 * model, as the trunk dialog's Save and the page's Apply do. The trunk is
 * found by its description. Run it from /usr/local/opnsense/mvc:
 *
 *   php sbc-trunk.php DESCRIPTION field=value [field=value ...]
 *   php sbc-trunk.php -d DESCRIPTION
 *   php sbc-trunk.php -g DESCRIPTION          print the trunk's fields
 *
 * A new trunk gets the model's defaults for every field not given. On any
 * validation message nothing is saved. Then it applies like sbc-set.php:
 * filter reload, template reload OPNsense/SBC, sbc reload (or start).
 * Lab only: not packaged.
 */

use OPNsense\Core\Backend;
use OPNsense\Core\Config;
use OPNsense\SBC\SBC;

require_once('script/load_phalcon.php');

const USAGE = "usage: php sbc-trunk.php DESCRIPTION field=value ... | -d DESCRIPTION | -g DESCRIPTION\n";

$args = array_slice($argv, 1);
$mode = 'set';
if (in_array($args[0] ?? '', ['-d', '-g'], true)) {
    $mode = array_shift($args) === '-d' ? 'delete' : 'get';
}
$descr = array_shift($args) ?? '';
if ($descr === '' || ($mode === 'set' && empty($args))) {
    fwrite(STDERR, USAGE);
    exit(2);
}

$mdl = new SBC();
$node = null;
$found = null;
foreach ($mdl->trunks->trunk->iterateItems() as $uuid => $item) {
    if ((string)$item->description === $descr) {
        $node = $item;
        $found = $uuid;
        break;
    }
}

if ($mode === 'get') {
    if ($node === null) {
        fwrite(STDERR, "no trunk {$descr}\n");
        exit(1);
    }
    echo "uuid={$found}\n";
    foreach ($node->iterateItems() as $key => $field) {
        if (!$field->isContainer()) {
            echo "{$key}=" . $field->getValue() . "\n";
        }
    }
    exit(0);
}
if ($mode === 'delete') {
    if ($node === null) {
        echo "not found\n";
        exit(0);
    }
    $mdl->trunks->trunk->del($found);
} else {
    if ($node === null) {
        $node = $mdl->trunks->trunk->Add();
        $node->description = $descr;
        echo "new trunk {$descr}\n";
    }
    foreach ($args as $arg) {
        if (strpos($arg, '=') === false) {
            fwrite(STDERR, USAGE);
            exit(2);
        }
        [$key, $value] = explode('=', $arg, 2);
        $field = preg_match('/^[a-z_]+$/', $key) ? $node->{$key} : null;
        if ($field === null || $field->isContainer()) {
            fwrite(STDERR, "no such trunk field: {$key}\n");
            exit(2);
        }
        echo "{$key}: '" . $field->getValue() . "' -> '{$value}'\n";
        $field->setValue($value);
    }
}

$messages = $mdl->performValidation();
if (count($messages) > 0) {
    foreach ($messages as $msg) {
        fwrite(STDERR, "refused: " . $msg->getField() . ": " . $msg->getMessage() . "\n");
    }
    exit(1);
}
$mdl->serializeToConfig();
Config::getInstance()->save(['description' => "os-sbc lab helper sbc-trunk.php: {$mode} {$descr}"]);
echo "saved\n";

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
    echo "applied: sbc {$action}: " . trim($backend->configdRun('sbc ' . $action)) . "\n";
}
