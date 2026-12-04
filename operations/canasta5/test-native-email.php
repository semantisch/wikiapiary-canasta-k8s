<?php
if ( !str_contains( $GLOBALS['wgServer'], 'localhost' ) || $GLOBALS['wgSMTP']['host'] !== 'smtp-capture' ) {
    throw new RuntimeException( 'Email test must use isolated capture service' );
}
$status = \MediaWiki\Mail\UserMailer::send(
    new \MediaWiki\Mail\MailAddress( 'upgrade-test@staging.invalid', 'Upgrade test' ),
    new \MediaWiki\Mail\MailAddress( 'wikiapiary@staging.invalid', 'WikiApiary' ),
    'WikiApiary upgrade rehearsal',
    "Confirmation delivery rehearsal. UTF-8: WikiApiary, Bienen, café.\nNo external delivery."
);
if ( !$status->isOK() ) {
    throw new RuntimeException( 'Native UserMailer failed: ' . json_encode( $status->getErrors() ) );
}
echo json_encode( [ 'native_mailer' => 'ok', 'destination' => 'isolated SMTP capture' ] ) . "\n";
