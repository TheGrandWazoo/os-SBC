<?php

/*
 * Spike #9 item 3: the automatic media-relay rule from ADR-SBC-0003 and
 * DES-SBC-0001 section 8, registered the way the plugin will register it.
 * Lab only; delete after the spike.
 */

function sbcspike9_firewall(\OPNsense\Firewall\Plugin $fw)
{
    $fw->registerFilterRule(
        500000,
        [
            'interface' => 'wan',
            'direction' => 'in',
            'ipprotocol' => 'inet',
            'protocol' => 'udp',
            'to' => '(self)',
            'to_port' => '10000:20000',
            'statetype' => 'keep',
            'quick' => true,
            '#ref' => 'ui/sbc/settings',
            'descr' => 'os-sbc spike9: media relay range',
        ]
    );
}
