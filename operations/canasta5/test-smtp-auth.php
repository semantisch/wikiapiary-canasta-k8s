<?php
// Authenticate using the new native transport, then QUIT. No message is sent.
require '/var/www/mediawiki/w/vendor/autoload.php';
require '/var/www/mediawiki/w/includes/Mail/UserMailer.php';
try {
    $smtp = [
        'host' => getenv( 'MW_SMTP_HOST' ),
        'port' => (int)getenv( 'MW_SMTP_PORT' ),
        'auth' => filter_var( getenv( 'MW_SMTP_AUTH' ), FILTER_VALIDATE_BOOLEAN ),
        'username' => getenv( 'MW_SMTP_USERNAME' ),
        'password' => getenv( 'MW_SMTP_PASSWORD' ),
    ];
    if ( !$smtp['auth'] || !$smtp['username'] || !$smtp['password'] ) {
        throw new RuntimeException( 'Authenticated SMTP configuration is incomplete' );
    }
    $factory = new ReflectionMethod( \MediaWiki\Mail\UserMailer::class, 'getSmtpTransport' );
    $transport = $factory->invoke( null, $smtp );
    $transport->getStream()->setTimeout( 20 );
    $transport->start();
    $property = new ReflectionProperty( $transport->getStream(), 'stream' );
    $metadata = stream_get_meta_data( $property->getValue( $transport->getStream() ) );
    if ( empty( $metadata['crypto']['protocol'] ) ) {
        $transport->stop();
        throw new RuntimeException( 'SMTP connection is not encrypted' );
    }
    $transport->stop();
    echo json_encode( [ 'native_smtp_authentication' => true,
        'tls_protocol' => $metadata['crypto']['protocol'], 'message_sent' => false ] ) . "\n";
} catch ( Throwable $error ) {
    // Transport diagnostics may contain authentication exchanges.
    fwrite( STDERR, 'SMTP authentication check failed: ' . get_class( $error ) . "\n" );
    exit( 1 );
}
